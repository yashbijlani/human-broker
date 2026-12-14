import json
import httpx
from app.ai.json_output import parse_and_validate_json
from app.ai.provider import AIProvider, AIProviderError, AIResponse, AIUsage, ChatMessage, StructuredAIResponse, T
from app.core.config import Settings


class OpenAICompatibleProvider(AIProvider):
    name = "openai_compatible"

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ):
        self.settings = settings
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(
            base_url=settings.ai_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            timeout=httpx.Timeout(60.0, connect=15.0),
            transport=transport,
        )

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        selected_model = model or self.settings.ai_fast_model
        try:
            response = await self.client.post(
                "chat/completions",
                json={
                    "model": selected_model,
                    "messages": [message.model_dump() for message in messages],
                    "temperature": 0.2,
                    "max_tokens": 4096,
                },
            )
        except httpx.HTTPError as exc:
            raise AIProviderError(self.name, "chat_completions", None, type(exc).__name__) from exc
        if response.is_error:
            raise AIProviderError(
                self.name, "chat_completions", response.status_code, response.text[:300]
            )
        if len(response.content) > 4_000_000:
            raise AIProviderError(self.name, "chat_completions", response.status_code, "Provider response exceeded size cap")
        payload = response.json()
        usage = payload.get("usage", {})
        return AIResponse(
            content=payload["choices"][0]["message"]["content"],
            model=payload.get("model", selected_model),
            usage=AIUsage(
                input_tokens=usage.get("prompt_tokens") or usage.get("input_tokens"),
                output_tokens=usage.get("completion_tokens") or usage.get("output_tokens"),
            ),
        )

    async def structured_output(
        self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None
    ) -> StructuredAIResponse[T]:
        selected = model or self.settings.ai_reasoning_model
        schema_instruction = ChatMessage(
            role="system",
            content=(
                "Return ONLY a single valid JSON object matching this JSON Schema. "
                "Do not wrap in markdown commentary:\n"
                + json.dumps(schema.model_json_schema())
            ),
        )
        response = await self.chat([*messages, schema_instruction], model=selected)
        validated = parse_and_validate_json(response.content, schema)
        return StructuredAIResponse(
            data=validated,
            model=response.model,
            protocol=response.protocol,
            usage=response.usage,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        response = await self.client.post(
            "embeddings", json={"model": self.settings.ai_embedding_model, "input": texts}
        )
        response.raise_for_status()
        return [item["embedding"] for item in response.json()["data"]]

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def moderate(self, text: str) -> bool:
        lowered = text.lower()
        return not any(
            term in lowered for term in ("doxx", "stalk", "leak their phone", "without consent")
        )
