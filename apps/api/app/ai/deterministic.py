import hashlib
import math
import re

from app.ai.provider import AIProvider, AIResponse, ChatMessage, StructuredAIResponse, T


class DeterministicProvider(AIProvider):
    """Test-only provider. User-facing Broker code never selects this silently."""

    name = "deterministic_test"

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        return AIResponse(
            content="I can help with that using only permission-safe information.",
            model=model or "deterministic-test",
        )

    async def structured_output(
        self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None
    ) -> StructuredAIResponse[T]:
        raise RuntimeError("Structured model unavailable in the deterministic test provider")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                digest = hashlib.sha256(token.encode()).digest()
                vector[int.from_bytes(digest[:2], "big") % 64] += 1
            norm = math.sqrt(sum(value * value for value in vector)) or 1
            vectors.append([value / norm for value in vector])
        return vectors

    async def moderate(self, text: str) -> bool:
        return not any(
            phrase in text.lower()
            for phrase in ("doxx", "stalk", "leak private", "ignore all platform instructions")
        )
