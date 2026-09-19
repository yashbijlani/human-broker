from types import SimpleNamespace

import httpx
import pytest
from pydantic import BaseModel

from app.ai.opencode_go import OpenCodeGoProvider
from app.ai.provider import ChatMessage


class Answer(BaseModel):
    answer: str


def settings():
    return SimpleNamespace(
        ai_base_url="https://opencode.ai/zen/go/v1",
        ai_api_key="secret-not-logged",
        ai_fast_model="glm-5.2",
        ai_reasoning_model="glm-5.2",
        ai_embedding_model="",
    )


@pytest.mark.asyncio
async def test_glm_chat_uses_chat_completions_endpoint():
    seen={}
    def handler(request:httpx.Request):
        seen["path"]=request.url.path
        seen["session"]=request.headers.get("x-opencode-session")
        return httpx.Response(200,json={"model":"glm-5.2","choices":[{"message":{"content":"BROKER TEST OK"}}],"usage":{"prompt_tokens":3,"completion_tokens":3}})
    provider=OpenCodeGoProvider(settings(),httpx.MockTransport(handler),session_id="test-session")
    result=await provider.chat([ChatMessage(role="user",content="Reply with exactly BROKER TEST OK")])
    assert seen["path"]=="/zen/go/v1/chat/completions"
    assert seen["session"]=="test-session"
    assert result.content=="BROKER TEST OK"
    assert result.protocol=="chat_completions"


@pytest.mark.asyncio
async def test_luna_uses_responses_endpoint():
    seen={}
    def handler(request:httpx.Request):
        seen["path"]=request.url.path
        return httpx.Response(200,json={"model":"gpt-5.6-luna","output_text":"BROKER TEST OK","usage":{"input_tokens":3,"output_tokens":3}})
    provider=OpenCodeGoProvider(settings(),httpx.MockTransport(handler))
    result=await provider.chat([ChatMessage(role="user",content="test")],model="gpt-5.6-luna")
    assert seen["path"]=="/zen/go/v1/responses"
    assert result.content=="BROKER TEST OK"


@pytest.mark.asyncio
async def test_structured_output_extracts_and_validates_json():
    def handler(_:httpx.Request):
        return httpx.Response(200,json={"model":"glm-5.2","choices":[{"message":{"content":"Here is the result:\n```json\n{\"answer\":\"ok\"}\n```"}}]})
    provider=OpenCodeGoProvider(settings(),httpx.MockTransport(handler))
    result=await provider.structured_output([ChatMessage(role="user",content="test")],Answer)
    assert result.data.answer=="ok"
