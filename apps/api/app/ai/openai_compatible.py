import json

import httpx

from app.ai.provider import AIProvider, AIResponse, AIUsage, ChatMessage, StructuredAIResponse, T
from app.core.config import Settings


class OpenAICompatibleProvider(AIProvider):
    name = "openai_compatible"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(
            # Relative endpoint paths must retain a provider base path such as
            # /v1. A leading slash would incorrectly request /chat/completions.
            base_url=settings.ai_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            timeout=45,
        )

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        selected_model = model or self.settings.ai_fast_model
        response = await self.client.post(
            "chat/completions",
            json={
                "model": selected_model,
                "messages": [message.model_dump() for message in messages],
                "temperature": 0.2,
            },
        )
        response.raise_for_status()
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
        payload = {
            "model": model or self.settings.ai_reasoning_model,
            "messages": [message.model_dump() for message in messages],
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": False,
                    "schema": schema.model_json_schema(),
                },
            },
        }
        response = await self.client.post("chat/completions", json=payload)
        response.raise_for_status()
        response_payload = response.json()
        content = response_payload["choices"][0]["message"]["content"]
        usage = response_payload.get("usage", {})
        return StructuredAIResponse(
            data=schema.model_validate(json.loads(content)),
            model=response_payload.get("model", payload["model"]),
            protocol="chat_completions",
            usage=AIUsage(
                input_tokens=usage.get("prompt_tokens") or usage.get("input_tokens"),
                output_tokens=usage.get("completion_tokens") or usage.get("output_tokens"),
            ),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        response = await self.client.post(
            "embeddings", json={"model": self.settings.ai_embedding_model, "input": texts}
        )
        response.raise_for_status()
        return [item["embedding"] for item in response.json()["data"]]

    async def moderate(self, text: str) -> bool:
        lowered = text.lower()
        return not any(
            term in lowered for term in ("doxx", "stalk", "leak their phone", "without consent")
        )
