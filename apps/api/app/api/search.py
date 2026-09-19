from uuid import UUID, uuid4

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, DB
from app.domain.policy import ActorContext, PolicyEngine, PolicySnapshot
from app.models.entities import (
    InteractionPolicy,
    PersonFact,
    Profile,
    SearchProjection,
    SearchSession,
    User,
)
from app.schemas.search import CandidateResult, MatchEvidence, SearchIntent, SearchRequest, SearchResponse
from app.services.intent import IntentParser
from app.services.matching import CandidateScorer, RetrievedCandidate, grounded_reasons
from app.services.projections import projection_for_intent

router = APIRouter(prefix="/people", tags=["discovery"])
MORE_PHRASES = ("more people", "more matches", "show more", "who else", "others", "next results")


def _policy_snapshot(policy: InteractionPolicy) -> PolicySnapshot:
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


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, requester_id: CurrentUser, db: DB):
    parser = IntentParser()
    previous = await db.get(SearchSession, body.session_id) if body.session_id else None
    if previous and previous.requester_id != requester_id:
        previous = None

    wants_more = previous is not None and any(phrase in body.query.lower() for phrase in MORE_PHRASES)
    if previous:
        # The structured state is authoritative. Re-parsing a concatenated chat
        # transcript causes category drift and makes follow-up filtering brittle.
        current_intent = SearchIntent.model_validate(previous.intent)
        intent = current_intent if wants_more else parser.refine(current_intent, body.query)
    else:
        intent = parser.parse(body.query)

    requester = await db.get(User, requester_id)
    projection_type = projection_for_intent(intent.intent_type)
    rows = (
        await db.execute(
            select(SearchProjection, Profile, User, InteractionPolicy)
            .join(Profile, Profile.user_id == SearchProjection.user_id)
            .join(User, User.id == SearchProjection.user_id)
            .join(InteractionPolicy, InteractionPolicy.user_id == SearchProjection.user_id)
            .where(
                SearchProjection.projection_type == projection_type,
                SearchProjection.user_id != requester_id,
            )
            .limit(200)
        )
    ).all()

    engine = PolicyEngine()
    candidates: list[RetrievedCandidate] = []
    authorization: dict[UUID, tuple[ActorContext, PolicySnapshot]] = {}
    already_shown = set(previous.ordered_candidate_ids or []) if wants_more and previous else set()

    for projection, profile, target, policy in rows:
        if str(target.id) in already_shown:
            continue
        actor = ActorContext(requester_id, requester.verification_level)
        snapshot = _policy_snapshot(policy)
        if not engine.can_discover(actor, snapshot).allowed:
            continue

        fact_ids = projection.attributes.get("fact_ids", [])
        facts = (
            list((await db.scalars(select(PersonFact).where(PersonFact.id.in_(fact_ids)))).all())
            if fact_ids
            else []
        )
        evidence = [
            {"id": fact.id, "value": fact.value, "source_type": fact.source_type.value}
            for fact in facts
        ]
        candidates.append(
            RetrievedCandidate(
                target.id,
                profile.display_name,
                profile.headline,
                profile.city,
                projection.document,
                projection.attributes,
                evidence,
                verification=target.verification_level.value,
            )
        )
        authorization[target.id] = (actor, snapshot)

    ranked = CandidateScorer().rank(intent, candidates)[: body.limit]
    results: list[CandidateResult] = []
    for candidate, score, evidence in ranked:
        actor, snapshot = authorization[candidate.user_id]
        intro_allowed = engine.can_request_introduction(actor, snapshot, intent.intent_type).allowed
        results.append(
            CandidateResult(
                user_id=candidate.user_id,
                display_name=candidate.display_name,
                headline=candidate.headline,
                approximate_location=candidate.city,
                relevant_attributes=[item["value"] for item in evidence[:3]],
                evidence=[
                    MatchEvidence(
                        fact_id=item["id"],
                        claim=item["value"],
                        relevance="Matches the stated intent",
                        source_type=item["source_type"],
                    )
                    for item in evidence
                ],
                reasons=grounded_reasons(evidence),
                can_request_introduction=intro_allowed,
                internal_score=score,
            )
        )

    session = previous or SearchSession(
        id=uuid4(), requester_id=requester_id, raw_query=body.query, intent={}, ordered_candidate_ids=[]
    )
    session.raw_query = intent.purpose
    session.intent = intent.model_dump(mode="json")
    result_ids = [str(result.user_id) for result in results]
    session.ordered_candidate_ids = (
        [*(previous.ordered_candidate_ids or []), *result_ids] if wants_more and previous else result_ids
    )
    db.add(session)
    await db.commit()

    suggestions = (
        ["Show me more people", "Only people available this week", "Prefer mutual connections"]
        if results
        else ["Relax the location constraint", "Remove availability filters", "Try related expertise"]
    )
    return SearchResponse(
        session_id=session.id,
        intent=intent,
        results=results,
        suggestions=suggestions,
    )
