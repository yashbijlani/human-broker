from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class ChatMessage(BaseModel):
    role: str
    content: str


class AIUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None


class AIResponse(BaseModel):
    content: str
    model: str
    protocol: str = "chat_completions"
    usage: AIUsage = Field(default_factory=AIUsage)


class StructuredAIResponse(BaseModel, Generic[T]):
    data: T
    model: str
    protocol: str
    usage: AIUsage = Field(default_factory=AIUsage)


class AIProviderError(RuntimeError):
    """Sanitized provider failure safe to expose in developer diagnostics."""

    def __init__(self, provider: str, protocol: str, status_code: int | None, detail: str):
        self.provider = provider
        self.protocol = protocol
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


class AIProvider(ABC):
    name: str

    @abstractmethod
    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse: ...

    async def chat_stream(
        self, messages: list[ChatMessage], *, model: str | None = None
    ) -> AsyncIterator[str]:
        """Token streaming. Providers with a streaming endpoint override this; the default
        yields the whole reply at once so every provider supports the same surface."""
        response = await self.chat(messages, model=model)
        yield response.content

    @abstractmethod
    async def structured_output(
        self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None
    ) -> StructuredAIResponse[T]: ...

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def moderate(self, text: str) -> bool: ...

    async def aclose(self) -> None:
        """Release transport resources; providers without a client can ignore this."""
        return None
