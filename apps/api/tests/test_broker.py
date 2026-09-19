from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.ai.deterministic import DeterministicProvider
from app.ai.gateway import AIGateway, AIOperationContext
from app.ai.openai_compatible import OpenAICompatibleProvider
from app.ai.opencode_go import OpenCodeGoProvider, OpenCodeProtocol
from app.ai.provider import ChatMessage
from app.core.errors import AIConfigurationError
from app.schemas.broker import BrokerPlan, BrokerState
from app.domain.types import IntentType
from app.schemas.search import SearchIntent
from app.services.broker import BrokerService


class FakeDB:
    def __init__(self): self.added=[]
    def add(self,item): self.added.append(item)
    async def flush(self): return None


def test_broker_state_round_trips_candidate_references():
    candidate=uuid4(); state=BrokerState(active_intent=SearchIntent(purpose="computer vision"),retrieved_candidates=[candidate],current_context="people")
    assert BrokerState.model_validate_json(state.model_dump_json()).retrieved_candidates[0]==candidate


def test_plan_rejects_unknown_tool():
    with pytest.raises(ValueError): BrokerPlan(action="execute_sql")


def test_opencode_go_routes_models_to_correct_protocol():
    settings=SimpleNamespace(ai_base_url="https://opencode.ai/zen/go/v1",ai_api_key="key",ai_fast_model="glm-5.2",ai_reasoning_model="glm-5.2",ai_embedding_model="")
    provider=OpenCodeGoProvider(settings)
    assert provider.protocol_for("glm-5.2")==OpenCodeProtocol.CHAT_COMPLETIONS
    assert provider.protocol_for("kimi-k2.6")==OpenCodeProtocol.CHAT_COMPLETIONS
    assert provider.protocol_for("gpt-5.6-luna")==OpenCodeProtocol.RESPONSES
    assert str(provider.client.base_url)=="https://opencode.ai/zen/go/v1/"


def test_openai_compatible_provider_preserves_base_path():
    settings=SimpleNamespace(ai_base_url="https://example.test/v1",ai_api_key="key",ai_fast_model="fast",ai_reasoning_model="reason",ai_embedding_model="embedding")
    provider=OpenAICompatibleProvider(settings)
    assert str(provider.client.base_url)=="https://example.test/v1/"


def test_gateway_requires_real_configuration():
    settings=SimpleNamespace(ai_api_key="",ai_provider="openai_compatible",ai_fast_model="fast",ai_reasoning_model="reason")
    with pytest.raises(AIConfigurationError): AIGateway(FakeDB(),AIOperationContext(None,None,"test"),settings=settings)


@pytest.mark.asyncio
async def test_explicit_test_provider_is_available_without_key():
    settings=SimpleNamespace(ai_api_key="",ai_provider="openai_compatible",ai_fast_model="fast",ai_reasoning_model="reason")
    gateway=AIGateway(FakeDB(),AIOperationContext(None,None,"test"),settings=settings,provider=DeterministicProvider())
    result=await gateway.chat([ChatMessage(role="user",content="hello")])
    assert result.model=="fast"
    assert len(gateway.db.added)==1


class FakeTools:
    def __init__(self): self.requested=None
    async def explain_candidate(self,candidate_id,intent): return SimpleNamespace(state_updates={},payload=None,message="grounded",suggestions=[],trace=SimpleNamespace())
    async def request_introduction(self,candidate_id,intent): self.requested=candidate_id; return SimpleNamespace(state_updates={},payload=None,message="created",suggestions=[],trace=SimpleNamespace())


@pytest.mark.asyncio
async def test_candidate_number_is_resolved_only_from_server_state():
    first,second=uuid4(),uuid4(); service=object.__new__(BrokerService); service.tools=FakeTools()
    state=BrokerState(active_intent=SearchIntent(intent_type=IntentType.PROFESSIONAL,purpose="find engineer"),retrieved_candidates=[first,second])
    plan=BrokerPlan(action="request_introduction",candidate_number=2)
    await service._execute(plan,state,"introduce me to #2","session",None)
    assert service.tools.requested==second


@pytest.mark.asyncio
async def test_invalid_candidate_reference_is_rejected():
    service=object.__new__(BrokerService); service.tools=FakeTools()
    state=BrokerState(active_intent=SearchIntent(purpose="find engineer"),retrieved_candidates=[uuid4()])
    with pytest.raises(Exception) as error: await service._execute(BrokerPlan(action="explain_candidate",candidate_number=2),state,"why #2","session",None)
    assert getattr(error.value,"code",None)=="candidate_reference_invalid"
