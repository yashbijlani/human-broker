from enum import StrEnum
import json
from uuid import uuid4

import httpx

from app.ai.json_output import parse_and_validate_json
from app.ai.provider import AIProvider, AIProviderError, AIResponse, AIUsage, ChatMessage, StructuredAIResponse, T
from app.core.config import Settings


class OpenCodeProtocol(StrEnum):
    CHAT_COMPLETIONS = "chat_completions"
    RESPONSES = "responses"


class OpenCodeGoProvider(AIProvider):
    name = "opencode_go"
    RESPONSE_MODELS = {"gpt-5.6-luna"}
    CHAT_COMPLETION_MODELS = {"glm-5.2", "glm-5.3-flash", "kimi-k2.6", "muse-ember-1.1"}

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        session_id: str | None = None,
        client: httpx.AsyncClient | None = None,
    ):
        self.settings = settings
        self.session_id = session_id or str(uuid4())
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(
            base_url=settings.ai_base_url.rstrip("/") + "/",
            headers={
                "Authorization": f"Bearer {settings.ai_api_key}",
                "Content-Type": "application/json",
                "x-opencode-client": "human-broker",
            },
            timeout=httpx.Timeout(60.0, connect=15.0),
            transport=transport,
        )

    def protocol_for(self, model: str) -> OpenCodeProtocol:
        normalized = model.lower().strip()
        if normalized in self.RESPONSE_MODELS or "luna" in normalized:
            return OpenCodeProtocol.RESPONSES
        if normalized in self.CHAT_COMPLETION_MODELS or normalized.startswith(("glm-", "kimi-", "gpt-", "claude-", "gemini-")):
            return OpenCodeProtocol.CHAT_COMPLETIONS
        raise AIProviderError(self.name, "unknown", None, f"No OpenCode Go protocol mapping for model '{model}'.")

    @staticmethod
    def _usage(payload: dict) -> AIUsage:
        usage = payload.get("usage") or {}
        return AIUsage(
            input_tokens=usage.get("prompt_tokens") or usage.get("input_tokens"),
            output_tokens=usage.get("completion_tokens") or usage.get("output_tokens"),
        )

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        detail = f"HTTP {response.status_code}"
        try:
            body = response.json()
            provider_message = body.get("error", {}).get("message") or body.get("message")
            if provider_message:
                detail += f": {str(provider_message)[:300]}"
        except ValueError:
            pass
        return detail

    async def _post(self, endpoint: str, payload: dict, protocol: OpenCodeProtocol) -> dict:
        try:
            response = await self.client.post(
                endpoint,
                json=payload,
                headers={"x-opencode-session": self.session_id},
            )
        except httpx.HTTPError as exc:
            raise AIProviderError(self.name, protocol.value, None, type(exc).__name__) from exc
        if response.is_error:
            raise AIProviderError(self.name, protocol.value, response.status_code, self._error_detail(response))
        if len(response.content) > 4_000_000:
            raise AIProviderError(self.name, protocol.value, response.status_code, "Provider response exceeded size cap")
        try:
            return response.json()
        except ValueError as exc:
            raise AIProviderError(self.name, protocol.value, response.status_code, "Provider returned non-JSON data") from exc

    async def chat_completions(self, messages: list[ChatMessage], model: str) -> AIResponse:
        payload = await self._post(
            "chat/completions",
            {"model": model, "messages": [message.model_dump() for message in messages], "temperature": 0.2, "max_tokens": 4096},
            OpenCodeProtocol.CHAT_COMPLETIONS,
        )
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(self.name, OpenCodeProtocol.CHAT_COMPLETIONS.value, 200, "Missing assistant content") from exc
        return AIResponse(content=content, model=payload.get("model", model), protocol=OpenCodeProtocol.CHAT_COMPLETIONS.value, usage=self._usage(payload))

    async def responses(self, messages: list[ChatMessage], model: str) -> AIResponse:
        payload = await self._post(
            "responses",
            {"model": model, "input": [message.model_dump() for message in messages], "max_output_tokens": 4096},
            OpenCodeProtocol.RESPONSES,
        )
        content = payload.get("output_text")
        if not content:
            text_parts = []
            for item in payload.get("output", []):
                for part in item.get("content", []):
                    if part.get("type") in {"output_text", "text"} and part.get("text"):
                        text_parts.append(part["text"])
            content = "\n".join(text_parts)
        if not content:
            raise AIProviderError(self.name, OpenCodeProtocol.RESPONSES.value, 200, "Missing response text")
        return AIResponse(content=content, model=payload.get("model", model), protocol=OpenCodeProtocol.RESPONSES.value, usage=self._usage(payload))

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        selected = model or self.settings.ai_fast_model
        protocol = self.protocol_for(selected)
        if protocol == OpenCodeProtocol.RESPONSES:
            return await self.responses(messages, selected)
        return await self.chat_completions(messages, selected)

    async def chat_stream(self, messages: list[ChatMessage], *, model: str | None = None):
        selected = model or self.settings.ai_fast_model
        if self.protocol_for(selected) == OpenCodeProtocol.RESPONSES:
            response = await self.chat(messages, model=selected)
            yield response.content
            return
        payload = {"model": selected, "messages": [m.model_dump() for m in messages], "temperature": 0.2, "stream": True, "max_tokens": 4096}
        try:
            async with self.client.stream(
                "POST", "chat/completions", json=payload,
                headers={"x-opencode-session": self.session_id},
            ) as response:
                if response.is_error:
                    await response.aread()
                    raise AIProviderError(self.name, OpenCodeProtocol.CHAT_COMPLETIONS.value, response.status_code, self._error_detail(response))
                buffer = ""
                streamed_chars = 0
                async for chunk in response.aiter_text():
                    streamed_chars += len(chunk)
                    if streamed_chars > 1_000_000 or len(buffer) > 1_000_000:
                        raise AIProviderError(self.name, OpenCodeProtocol.CHAT_COMPLETIONS.value, 200, "Provider stream exceeded size cap")
                    buffer += chunk
                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            return
                        try:
                            delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                        except (ValueError, KeyError, IndexError, TypeError):
                            continue
                        if delta:
                            yield delta
        except httpx.HTTPError as exc:
            raise AIProviderError(self.name, OpenCodeProtocol.CHAT_COMPLETIONS.value, None, type(exc).__name__) from exc

    async def structured_output(self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None) -> StructuredAIResponse[T]:
        selected = model or self.settings.ai_reasoning_model
        schema_instruction = ChatMessage(
            role="system",
            content=(
                "Return exactly one JSON value and no markdown or commentary. "
                "It must validate against this JSON Schema:\n" + json.dumps(schema.model_json_schema())
            ),
        )
        prompt_messages = [*messages, schema_instruction]
        response = await self.chat(prompt_messages, model=selected)
        validated = parse_and_validate_json(response.content, schema)
        return StructuredAIResponse(data=validated, model=response.model, protocol=response.protocol, usage=response.usage)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.settings.ai_embedding_model:
            raise AIProviderError(self.name, "embeddings", None, "No embedding model is configured for OpenCode Go")
        base = (getattr(self.settings, "ai_embedding_base_url", "") or "").rstrip("/")
        key = getattr(self.settings, "ai_embedding_api_key", "") or self.settings.ai_api_key
        body = {"model": self.settings.ai_embedding_model, "input": texts}
        try:
            if base:
                response = await self.client.post(
                    f"{base}/embeddings",
                    json=body,
                    headers={"Authorization": f"Bearer {key}", "x-opencode-session": self.session_id},
                )
            else:
                response = await self.client.post(
                    "embeddings", json=body, headers={"x-opencode-session": self.session_id}
                )
        except httpx.HTTPError as exc:
            raise AIProviderError(self.name, "embeddings", None, type(exc).__name__) from exc
        if response.is_error:
            raise AIProviderError(self.name, "embeddings", response.status_code, self._error_detail(response))
        payload = response.json()
        return [item["embedding"] for item in payload["data"]]

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def moderate(self, text: str) -> bool:
        lowered = text.lower()
        return not any(term in lowered for term in ("doxx", "stalk", "leak their phone", "without consent"))
