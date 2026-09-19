import hashlib
import math
import re
import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.policy import ActorContext, PolicyEngine, PolicySnapshot
from app.domain.types import IntroductionStatus, Visibility
from app.models.entities import (
    Conversation,
    ConversationMember,
    InteractionPolicy,
    Introduction,
    MemoryItem,
    PersonFact,
    PersonModel,
    PrivacyGrant,
    ProductEvent,
    Profile,
    Relationship,
    SearchProjection,
    SearchSession,
    User,
)
from app.schemas.broker import (
    ConversationPayload,
    IntroductionCardPayload,
    MemoryCard,
    MemoryPayload,
    MemoryProposalPayload,
    MessageCard,
    MessageListPayload,
    PersonCardPayload,
    ProfilePayload,
    ToolTrace,
)
from app.schemas.search import CandidateResult, MatchEvidence, SearchIntent
from app.services.inbox import InboxRankingService
from app.services.matching import CandidateScorer, RetrievedCandidate, grounded_reasons
from app.services.memory import MemoryService
from app.services.projections import projection_for_intent, sanitize_untrusted


@dataclass
class ToolResult:
    payload: object | None
    message: str
    suggestions: list[str]
    trace: ToolTrace
    state_updates: dict


def policy_snapshot(policy: InteractionPolicy) -> PolicySnapshot:
    return PolicySnapshot(
        discoverability=policy.profile_discoverability,
        search=policy.search,
        professional=policy.professional_introductions,
        dating=policy.dating_introductions,
        service=policy.service_inquiries,
        recruitment=policy.recruitment_inquiries,
        business=policy.business_inquiries,
        unsolicited_dm=policy.unsolicited_dms,
        contact_disclosure=policy.contact_information_disclosure,
        mutual_introductions=policy.mutual_connection_introductions,
        blocked_intents=tuple(policy.blocked_intent_types or []),
    )


def query_embedding(value: str) -> list[float]:
    vector=[0.0]*64
    for token in re.findall(r"[a-z0-9]+",value.lower()):
        vector[int.from_bytes(hashlib.sha256(token.encode()).digest()[:2],"big")%64]+=1
    norm=math.sqrt(sum(item*item for item in vector)) or 1
    return [item/norm for item in vector]


class BrokerTools:
    """Narrow, identity-bound tools. No method accepts an actor/user override."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id
        self.policy = PolicyEngine()

    def _result(self, tool: str, started: float, payload, message: str, *, suggestions=None, state=None, status="success"):
        return ToolResult(payload, message, suggestions or [], ToolTrace(tool=tool, arguments={}, status=status, duration_ms=round((time.perf_counter()-started)*1000), summary=message[:180]), state or {})

    async def search_people(self, intent: SearchIntent, *, previous_ids: list[UUID] | None = None, more: bool = False, limit: int = 5) -> ToolResult:
        started=time.perf_counter(); requester=await self.db.get(User,self.user_id); projection_type=projection_for_intent(intent.intent_type)
        vector=query_embedding(intent.purpose)
        lexical_rank=func.ts_rank_cd(func.to_tsvector("english",SearchProjection.document),func.plainto_tsquery("english",intent.purpose))
        semantic_similarity=1-SearchProjection.embedding.cosine_distance(vector)
        hybrid_rank=(semantic_similarity*.7)+(lexical_rank*.3)
        rows=(await self.db.execute(select(SearchProjection,Profile,User,InteractionPolicy).join(Profile,Profile.user_id==SearchProjection.user_id).join(User,User.id==SearchProjection.user_id).join(InteractionPolicy,InteractionPolicy.user_id==SearchProjection.user_id).where(SearchProjection.projection_type==projection_type,SearchProjection.user_id!=self.user_id).order_by(hybrid_rank.desc()).limit(100))).all()
        skip={str(value) for value in previous_ids or []} if more else set(); candidates=[]; auth={}; filtered=0
        for projection,profile,target,policy in rows:
            if str(target.id) in skip: continue
            actor=ActorContext(self.user_id,requester.verification_level); snapshot=policy_snapshot(policy)
            if not self.policy.can_discover(actor,snapshot).allowed: filtered+=1; continue
            fact_ids=projection.attributes.get("fact_ids",[]); facts=list((await self.db.scalars(select(PersonFact).where(PersonFact.id.in_(fact_ids)))).all()) if fact_ids else []
            evidence=[{"id":fact.id,"value":fact.value,"source_type":fact.source_type.value} for fact in facts]
            candidates.append(RetrievedCandidate(target.id,profile.display_name,profile.headline,profile.city,projection.document,projection.attributes,evidence,verification=target.verification_level.value)); auth[target.id]=(actor,snapshot)
        ranked=CandidateScorer().rank(intent,candidates)[:limit]; results=[]
        for candidate,score,evidence in ranked:
            actor,snapshot=auth[candidate.user_id]
            results.append(CandidateResult(user_id=candidate.user_id,display_name=candidate.display_name,headline=candidate.headline,approximate_location=candidate.city,relevant_attributes=[x["value"] for x in evidence[:3]],evidence=[MatchEvidence(fact_id=x["id"],claim=x["value"],relevance="Matches the stated intent",source_type=x["source_type"]) for x in evidence],reasons=grounded_reasons(evidence),can_request_introduction=self.policy.can_request_introduction(actor,snapshot,intent.intent_type).allowed,internal_score=score))
        self.db.add(ProductEvent(user_id=self.user_id,event_type="SEARCH_PERFORMED",properties={"intent":intent.intent_type.value,"returned":len(results),"permission_filtered":filtered}))
        payload=PersonCardPayload(people=results); message=f"I found {len(results)} permission-compatible {'person' if len(results)==1 else 'people'}." if results else "I couldn't find a permitted match with all of those constraints."
        suggestions=["Show me more people","Only people available this week","Why #1?"] if results else ["Relax the location constraint","Remove availability filters","Try related expertise"]
        return self._result("search_people",started,payload,message,suggestions=suggestions,state={"active_intent":intent,"retrieved_candidates":[r.user_id for r in results],"current_context":"people"})

    async def explain_candidate(self, candidate_id: UUID, intent: SearchIntent) -> ToolResult:
        started=time.perf_counter(); profile=await self.db.scalar(select(Profile).where(Profile.user_id==candidate_id)); policy=await self.db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id==candidate_id)); requester=await self.db.get(User,self.user_id)
        if not profile or not policy: raise AppError(404,"candidate_not_found","That candidate is no longer available.")
        actor=ActorContext(self.user_id,requester.verification_level); snapshot=policy_snapshot(policy)
        if not self.policy.can_discover(actor,snapshot).allowed: return self._result("get_match_evidence",started,None,"That profile is not discoverable in this context.",status="denied")
        projection=projection_for_intent(intent.intent_type); fact_rows=list((await self.db.scalars(select(PersonFact).where(PersonFact.user_id==candidate_id,PersonFact.deleted_at.is_(None),PersonFact.visibility.in_([Visibility.PUBLIC,projection])).limit(5))).all())
        reasons=[fact.value for fact in fact_rows]
        return self._result("get_match_evidence",started,None,f"{profile.display_name} was recommended because: "+("; ".join(reasons) if reasons else profile.headline),suggestions=["Introduce me to them","Show me more people"])

    async def check_introduction_eligibility(self, candidate_id: UUID, intent: SearchIntent) -> ToolResult:
        started=time.perf_counter(); target=await self.db.get(User,candidate_id); requester=await self.db.get(User,self.user_id); policy=await self.db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id==candidate_id)); profile=await self.db.scalar(select(Profile).where(Profile.user_id==candidate_id))
        if not target or not policy or not profile: raise AppError(404,"candidate_not_found","That candidate is no longer available.")
        decision=self.policy.can_request_introduction(ActorContext(self.user_id,requester.verification_level),policy_snapshot(policy),intent.intent_type)
        message=f"An introduction to {profile.display_name} is permitted for this context." if decision.allowed else f"An introduction to {profile.display_name} is not permitted for this context."
        return self._result("check_introduction_eligibility",started,None,message,suggestions=["Introduce me to them"] if decision.allowed else [],status="success" if decision.allowed else "denied")

    async def request_introduction(self, candidate_id: UUID, intent: SearchIntent) -> ToolResult:
        started=time.perf_counter(); target=await self.db.get(User,candidate_id); requester=await self.db.get(User,self.user_id); policy=await self.db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id==candidate_id)); target_profile=await self.db.scalar(select(Profile).where(Profile.user_id==candidate_id)); requester_profile=await self.db.scalar(select(Profile).where(Profile.user_id==self.user_id))
        if not target or not policy or not target_profile: raise AppError(404,"candidate_not_found","That candidate is no longer available.")
        decision=self.policy.can_request_introduction(ActorContext(self.user_id,requester.verification_level),policy_snapshot(policy),intent.intent_type)
        if not decision.allowed: return self._result("request_introduction",started,None,"Their policy does not permit this introduction.",status="denied")
        context=intent.purpose[:1000]; proposed=f"Hi {target_profile.display_name}, {requester_profile.display_name} would like to connect about: {context}"
        intro=Introduction(requester_id=self.user_id,target_id=candidate_id,intent_type=intent.intent_type,requester_context=context,proposed_message=proposed); self.db.add(intro); await self.db.flush(); self.db.add(ProductEvent(user_id=self.user_id,event_type="INTRO_REQUESTED",properties={"introduction_id":str(intro.id)}))
        payload=IntroductionCardPayload(introduction_id=intro.id,target_name=target_profile.display_name,status=intro.status.value,reason=context,proposed_message=proposed,shared=[requester_profile.display_name,requester_profile.headline,context],not_shared=["contact information","private AI profile","private memory"])
        return self._result("request_introduction",started,payload,f"Introduction request created for {target_profile.display_name}.",suggestions=["Show my introduction requests","Find more people"])

    async def get_my_profile(self) -> ToolResult:
        started=time.perf_counter(); profile=await self.db.scalar(select(Profile).where(Profile.user_id==self.user_id)); model=await self.db.scalar(select(PersonModel).where(PersonModel.user_id==self.user_id)); facts=list((await self.db.scalars(select(PersonFact).where(PersonFact.user_id==self.user_id,PersonFact.deleted_at.is_(None)))).all())
        sections={category:[{"id":str(f.id),"content":f.value,"source":f.source_type.value,"confidence":f.confidence,"visibility":f.visibility.value} for f in facts if f.category==category] for category in ("professional","capability","interest","goal","preference","objective","experience")}
        return self._result("get_my_profile",started,ProfilePayload(profile={"display_name":profile.display_name,"headline":profile.headline,"bio":profile.bio,"city":profile.city},sections=sections),"Here is your structured AI profile. Every claim includes provenance and visibility.",suggestions=["Show my AI memory","Update my preferences"])

    async def get_my_memory(self) -> ToolResult:
        started=time.perf_counter(); items=await MemoryService(self.db).list(self.user_id)
        payload=MemoryPayload(memories=[MemoryCard(id=x.id,content=x.content,memory_type=x.memory_type,source=x.source,confidence=x.confidence,visibility=x.visibility.value,status=x.status) for x in items])
        return self._result("get_my_memory",started,payload,f"You have {len(items)} inspectable memory items.",suggestions=["Remember that I prefer startup founders","Show my AI profile"])

    async def propose_memory(self, content: str, source_ref: str) -> ToolResult:
        started=time.perf_counter(); item=await MemoryService(self.db).propose(self.user_id,content,source_ref=source_ref)
        payload=MemoryProposalPayload(memory=MemoryCard(id=item.id,content=item.content,memory_type=item.memory_type,source=item.source,confidence=item.confidence,visibility=item.visibility.value,status=item.status))
        return self._result("update_my_memory",started,payload,"I prepared a private memory update. It will not affect your model until you confirm it.",suggestions=[])

    async def list_connections(self) -> ToolResult:
        started=time.perf_counter(); rows=(await self.db.execute(select(Relationship,Profile).join(Profile,Profile.user_id==Relationship.to_user_id).where(Relationship.from_user_id==self.user_id,Relationship.status=="active"))).all()
        people=[CandidateResult(user_id=profile.user_id,display_name=profile.display_name,headline=profile.headline,approximate_location=profile.city,evidence=[],reasons=[f"Existing {relationship.relationship_type} relationship"],can_request_introduction=False,internal_score=1) for relationship,profile in rows]
        return self._result("list_connections",started,PersonCardPayload(people=people),f"You have {len(people)} visible connections.")

    async def list_introductions(self) -> ToolResult:
        started=time.perf_counter(); introductions=list((await self.db.scalars(select(Introduction).where(or_(Introduction.requester_id==self.user_id,Introduction.target_id==self.user_id)).order_by(Introduction.created_at.desc()).limit(30))).all())
        cards=[]
        for intro in introductions:
            other_id=intro.target_id if intro.requester_id==self.user_id else intro.requester_id; profile=await self.db.scalar(select(Profile).where(Profile.user_id==other_id))
            cards.append(MessageCard(conversation_id=intro.id,participant_name=profile.display_name if profile else "Unknown person",preview=intro.proposed_message,category=f"introduction:{intro.status.value}",reason="sent" if intro.requester_id==self.user_id else "received",score=1.0 if intro.status==IntroductionStatus.PENDING else .5,needs_response=intro.target_id==self.user_id and intro.status==IntroductionStatus.PENDING))
        return self._result("list_introductions",started,MessageListPayload(messages=cards),f"You have {len(cards)} introduction requests.",state={"current_context":"connections"})

    async def search_messages(self, query: str) -> ToolResult:
        started=time.perf_counter(); ranked=await InboxRankingService().rank_messages(self.db,self.user_id,query=query)
        payload=MessageListPayload(messages=[MessageCard(**item.__dict__) for item in ranked])
        return self._result("search_messages",started,payload,f"I ranked {len(ranked)} conversations using response need, opportunity, urgency, recency, and your query.",suggestions=["Summarize conversation #1","Which ones need a response?"],state={"current_context":"messages","retrieved_conversations":[x.conversation_id for x in ranked]})

    async def get_conversation(self, conversation_id: UUID) -> tuple[str,list[dict]]:
        member=await self.db.scalar(select(ConversationMember).where(ConversationMember.conversation_id==conversation_id,ConversationMember.user_id==self.user_id,ConversationMember.blocked.is_(False)))
        if not member: raise AppError(403,"conversation_forbidden","You cannot access that conversation.")
        other=await self.db.scalar(select(ConversationMember).where(ConversationMember.conversation_id==conversation_id,ConversationMember.user_id!=self.user_id)); profile=await self.db.scalar(select(Profile).where(Profile.user_id==other.user_id)) if other else None
        from app.models.entities import Message
        rows=list((await self.db.scalars(select(Message).where(Message.conversation_id==conversation_id).order_by(Message.created_at).limit(100))).all())
        return profile.display_name if profile else "Unknown member",[{"sender":"me" if row.sender_id==self.user_id else "them","content":sanitize_untrusted(row.content),"created_at":row.created_at.isoformat()} for row in rows]
