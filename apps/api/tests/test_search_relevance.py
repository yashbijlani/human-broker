"""Relevance-gate regressions: browse queries, gender terms, negation, draft exclusion."""

import uuid

import pytest

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import SenderEvaluationBatch
from app.agent.text import build_search_criteria, is_browse_query, score_candidate_profile
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import PendingOutreach, Profile, User


def _relevant(query: str, candidate_text: str) -> bool:
    return score_candidate_profile(query, candidate_text)["query_relevant"]


def test_browse_queries_have_no_filter_to_fail():
    chef = "Paris chef who bakes sourdough and runs a tiny bistro. Gender: man"
    assert is_browse_query("find me 3 more random people")
    assert _relevant("find me 3 more random people", chef)
    assert _relevant("find me someone nice to chat with", chef)


def test_gender_terms_match_the_stated_gender_line():
    woman = "Designer in Austin. Gender: woman\n\nInterests: pottery, jazz"
    man = "Designer in Austin. Gender: man\n\nInterests: pottery, jazz"
    assert _relevant("find me 5 women", woman)
    assert not _relevant("find me 5 women", man)
    assert _relevant("find me men who like pottery", man)


def test_gender_conflict_overrides_trait_overlap():
    man_climate = "Climate data scientist in Singapore. Gender: man\nInterests: botany"
    woman_climate = "Climate data scientist in Zurich. Gender: woman\nInterests: botany"
    other_climate = "Climate data scientist in Zurich. Gender: other\nInterests: botany"
    # The live-testing failure: trait + city hit, gender wrong.
    assert not _relevant("find me a woman who works in climate data in Zurich", man_climate)
    assert not _relevant("find me a woman who works in climate data in Zurich", other_climate)
    assert _relevant("find me a woman who works in climate data in Zurich", woman_climate)
    # No conflict when the query asks for both, and browse queries stay ungated.
    assert _relevant("find me women and men who work in climate data", man_climate)
    assert _relevant("find me 3 more random people", man_climate)


def test_multilingual_search_openers_are_discovery():
    from app.agent.text import classify_user_message

    for text in (
        "finde mir einen Robotik-Ingenieur in Tokio",
        "búscame una diseñadora que sepa Rust",
        "trouve-moi quelqu'un qui aime la rando",
        "estou procurando um engenheiro backend",
    ):
        assert classify_user_message(text).intent == "discover_people", text


def test_negation_excludes_the_named_trait():
    pottery = "Designer in Austin. Gender: woman\n\nInterests: pottery, jazz"
    assert not _relevant("find people who do not like pottery", pottery)
    assert _relevant("find people who like jazz", pottery)


def test_residence_verbs_are_not_trait_evidence():
    # "lives in" appears in almost every profile, so counting it as a query hit
    # made every candidate relevant to every search (live dispatch bug, Dec 2026:
    # an astronaut-ballerina-in-Antarctica query matched three unrelated people).
    copenhagen = (
        "Backend engineer. Lives in Copenhagen. Gender: woman\n\n"
        "Interests: vinyl, modular synths"
    )
    assert not _relevant(
        "find me a 90-year-old astronaut ballerina who lives in Antarctica", copenhagen
    )
    assert not _relevant("find me a fire juggler based somewhere sunny", copenhagen)
    # Genuine trait queries still match, including with residence framing.
    assert _relevant("find me a backend engineer based in Copenhagen", copenhagen)
    assert _relevant("find me someone who collects vinyl and builds modular synths", copenhagen)


def test_location_alone_does_not_satisfy_a_trait_query():
    baker = "Baker in Berlin. Gender: woman\n\nInterests: sourdough, cycling"
    assert not _relevant("find me jazz people in Berlin", baker)
    # A pure location query is still answered by location.
    assert _relevant("find me people in Berlin", baker)


class _EmptyRankingGateway:
    async def structured_output(self, _messages, _schema, **_kwargs):
        return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")


@pytest.mark.asyncio
async def test_discovery_excludes_the_unsent_draft(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)
    monkeypatch.setattr(
        PersonalAgentEngine, "_gateway", lambda self, _uid, _op: _EmptyRankingGateway()
    )

    suffix = uuid.uuid4().hex[:8]
    created_ids: list[uuid.UUID] = []
    async with SessionLocal() as db:
        try:
            sender = await provision_user_records(
                db, email=f"draft-{suffix}@test.local", display_name="Draft Sender",
                password_hash="x",
            )
            created_ids.append(sender.id)
            candidates = []
            for index in range(5):
                person = await provision_user_records(
                    db,
                    email=f"draft-cand-{index}-{suffix}@test.local",
                    display_name=f"Draft Candidate {index}",
                    password_hash="x",
                )
                created_ids.append(person.id)
                from sqlalchemy import select

                profile = await db.scalar(
                    select(Profile).where(Profile.user_id == person.id)
                )
                assert profile is not None
                profile.headline = "Touring musician and songwriter"
                profile.profile_markdown = (
                    f"# Draft Candidate {index}\n\n## Summary\n\n"
                    "Touring musician in Berlin looking to jam."
                )
                candidates.append(person)
            await db.flush()

            # The newest unsent draft already holds candidate 0; a follow-up
            # search must not offer them again.
            db.add(
                PendingOutreach(
                    user_id=sender.id,
                    search_intent="find me musicians in Berlin",
                    search_criteria={},
                    selected_candidates=[
                        {
                            "recipient_user_id": str(candidates[0].id),
                            "recipient_name": candidates[0].display_name,
                        }
                    ],
                )
            )
            await db.commit()

            engine = PersonalAgentEngine(db=db)
            sender_profile = await engine.ensure_profile(sender)
            criteria = build_search_criteria("find me musicians in Berlin", max_results=5)
            found, _summary = await engine.discover_and_rank_candidates(
                sender=sender, sender_profile=sender_profile, criteria=criteria
            )
            found_ids = {str(c["recipient_user_id"]) for c in found}
            assert str(candidates[0].id) not in found_ids
            assert len(found) >= 1
        finally:
            rollback_ids = list(created_ids)
    async with SessionLocal() as db:
        for person_id in rollback_ids:
            person = await db.get(User, person_id)
            if person is not None:
                await db.delete(person)
        await db.commit()


def test_i_need_a_person_is_discovery():
    from app.agent.text import classify_user_message

    found = classify_user_message("I need a technical writer for API documentation")
    assert found.intent == "discover_people"
    # Artifact requests still win: needing a thing is not needing a person.
    assert classify_user_message("I need a recipe for pancakes").intent != "discover_people"


def test_two_term_trait_needs_both_terms():
    # The live-testing failure: "security researcher" dispatched ML researchers on the
    # single shared word "researcher".
    ml = "Applied ML researcher in Toronto. Gender: woman\nSkills: evaluation, PyTorch"
    sec = "Security researcher in Berlin. Gender: man\nSkills: threat modeling, reverse engineering"
    assert not _relevant("find me a security researcher", ml)
    assert _relevant("find me a security researcher", sec)


def test_impossible_conjunction_is_irrelevant():
    # Every candidate misses most conjuncts; none may dispatch on a coincidental hit.
    baker = "Baker in Berlin. Gender: woman\nInterests: sourdough, jazz"
    assert not _relevant(
        "find me a woman in her 30s in Berlin who is a Rust backend engineer, "
        "climbs, speaks Spanish, and is finishing a PhD in climate science",
        baker,
    )


def test_temporal_words_are_not_traits():
    boulderer = "Designer in Austin. Gender: man\nInterests: bouldering, ceramics"
    baker = "Baker in Austin. Gender: woman\nInterests: sourdough"
    query = "find me someone free this weekend to go bouldering"
    assert _relevant(query, boulderer)
    assert not _relevant(query, baker)


def test_gender_only_query_still_works():
    woman = "Chef in Paris. Gender: woman\nSkills: sourdough"
    man = "Chef in Paris. Gender: man\nSkills: sourdough"
    assert _relevant("find me a woman", woman)
    assert not _relevant("find me a woman", man)
