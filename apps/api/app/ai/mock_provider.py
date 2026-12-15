import hashlib
import json
import math
import re

from app.agent.protocol import (
    AgentIntentClassification,
    CompatibilityEvaluation,
    IncomingRerankItem,
    IncomingRerankResult,
    SearchCriteria,
    SenderCandidateMatch,
    SenderEvaluationBatch,
    WikiSynthesisResult,
)
from app.agent.text import STOPWORDS, classify_user_message, extract_keywords  # noqa: F401 (re-exported)
from app.agent.wiki import deterministic_profile_ingest
from app.ai.provider import AIProvider, AIResponse, AIUsage, ChatMessage, StructuredAIResponse, T

class MockLLMProvider(AIProvider):
    """Configurable Mock LLM provider for local development and deterministic testing."""

    name = "mock"

    async def chat(self, messages: list[ChatMessage], *, model: str | None = None) -> AIResponse:
        user_msg = next((m.content for m in reversed(messages) if m.role == "user"), "")
        system_msg = next((m.content for m in messages if m.role == "system"), "")

        # Extract user's current profile.md if included in system/user context
        profile_match = re.search(r"```markdown\n(.*?)```", system_msg + "\n" + user_msg, re.DOTALL)
        profile_text = profile_match.group(1).strip() if profile_match else ""

        lower = user_msg.lower()
        if "cover every capability" in system_msg:
            content = (
                "Here's what I can do for you:\n\n"
                "- Learn about you and keep a private profile you approve.\n"
                "- Find people: friends, sparring or activity partners, collaborators, "
                "and co-founders or business partners.\n"
                "- Hiring both ways: find candidates, or find a job that fits you.\n"
                "- Dating introductions on your stated preferences and dealbreakers.\n"
                "- Manage your inbox: rank, filter or summarize incoming requests.\n"
                "- Broker introductions — nothing sent without your approval."
            )
        elif "what do you know about me" in lower or "what have you learned" in lower:
            content = (
                "Here is what I currently maintain in your persistent `profile.md` knowledge base:\n\n"
                + (profile_text if profile_text else "Your profile is just getting started.")
                + "\n\nTell me anytime if you'd like to refine, add, or correct anything."
            )
        else:
            content = (
                "I've noted that and integrated the relevant details into your `profile.md` wiki. "
                "Whenever you're ready to meet someone specific, tell me who you're looking for and "
                "I'll search compatible profiles and reach out to their agents."
            )

        return AIResponse(
            content=content,
            model=model or "mock-human-broker-v1",
            protocol="mock",
            usage=AIUsage(input_tokens=120, output_tokens=60),
        )

    async def chat_stream(
        self, messages: list[ChatMessage], *, model: str | None = None
    ):
        response = await self.chat(messages, model=model)
        for word in response.content.split(" "):
            yield word + " "

    async def structured_output(
        self, messages: list[ChatMessage], schema: type[T], *, model: str | None = None
    ) -> StructuredAIResponse[T]:
        combined = "\n".join(f"{m.role}: {m.content}" for m in messages)
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")

        schema_name = schema.__name__

        if schema_name == "AgentIntentClassification":
            # Extract "Latest User Message:" if formatted
            m = re.search(r"Latest User Message:\s*(.*)", last_user, re.DOTALL)
            raw_text = m.group(1).strip() if m else last_user
            data = classify_user_message(raw_text)
            return StructuredAIResponse(data=schema.model_validate(data.model_dump()), model="mock-v1", protocol="mock")

        if schema_name == "WikiPatchResult":
            # The mock has no patch planner; defer to the deterministic full ingest path.
            return StructuredAIResponse(
                data=schema.model_validate({"needs_full_rewrite": True}),
                model="mock-v1",
                protocol="mock",
            )

        if schema_name == "WikiSynthesisResult":
            name_m = re.search(r"User Display Name:\s*(.+)", last_user)
            display_name = name_m.group(1).strip() if name_m else "User"
            md_m = re.search(r"Current `profile\.md`:\n```markdown\n(.*?)\n```", last_user, re.DOTALL)
            current_md = md_m.group(1) if md_m else ""
            msg_m = re.search(r"Latest User Message:\n(.*)", last_user, re.DOTALL)
            user_text = msg_m.group(1).strip() if msg_m else last_user
            res = deterministic_profile_ingest(display_name, current_md, {}, user_text)
            return StructuredAIResponse(data=schema.model_validate(res.model_dump()), model="mock-v1", protocol="mock")

        if schema_name == "SearchCriteria":
            kws = extract_keywords(last_user)[:8]
            data = SearchCriteria(
                intent_summary=last_user.strip()[:200],
                keywords=kws,
                desired_skills=[k for k in kws if k in {"rust", "python", "typescript", "react", "design", "systems", "ml", "ai", "product", "engineering", "founder"}],
                desired_interests=[k for k in kws if k not in {"rust", "python", "typescript", "react"}][:4],
                desired_goals=["meaningful 1-on-1 collaboration", "building thoughtful technology"],
                preferences=["high-signal conversation"],
                max_results=3,
            )
            return StructuredAIResponse(data=schema.model_validate(data.model_dump()), model="mock-v1", protocol="mock")

        if schema_name == "SenderEvaluationBatch":
            # Parse candidate JSON list from prompt
            candidates_m = re.search(r"CANDIDATES_JSON:\n(\[.*\])", last_user, re.DOTALL)
            candidates = json.loads(candidates_m.group(1)) if candidates_m else []
            matches: list[SenderCandidateMatch] = []
            for idx, cand in enumerate(candidates[:3]):
                score = cand.get("heuristic_score", max(72, 92 - idx * 7))
                matches.append(
                    SenderCandidateMatch(
                        candidate_user_id=str(cand["user_id"]),
                        match_score=score,
                        should_request_intro=True,
                        sender_reason=(
                            f"Selected {cand['display_name']} because their profile highlights "
                            f"{cand.get('headline') or 'complementary expertise and aligned goals'}, "
                            f"which directly fits your search intent."
                        ),
                    )
                )
            names = ", ".join(c["display_name"] for c in candidates[: len(matches)])
            summary = (
                f"I evaluated the network and identified {len(matches)} strong match(es): {names}."
                if matches
                else "I searched the network but didn't find matching profiles yet."
            )
            batch = SenderEvaluationBatch(selected_matches=matches, agent_summary_to_user=summary)
            return StructuredAIResponse(data=schema.model_validate(batch.model_dump()), model="mock-v1", protocol="mock")

        if schema_name == "CompatibilityEvaluation":
            # Compute overlap between sender profile and recipient profile
            sender_m = re.search(r"SENDER_PROFILE:\n(.*?)\nRECIPIENT_PROFILE:", last_user, re.DOTALL)
            recip_m = re.search(r"RECIPIENT_PROFILE:\n(.*?)\nSEARCH_INTENT:", last_user, re.DOTALL)
            sender_text = sender_m.group(1) if sender_m else last_user
            recip_text = recip_m.group(1) if recip_m else last_user

            sender_kws = set(extract_keywords(sender_text))
            recip_kws = set(extract_keywords(recip_text))
            shared = sorted(sender_kws & recip_kws)[:5]
            complementary = sorted(sender_kws - recip_kws)[:4]
            score = min(96, max(68, 74 + len(shared) * 4))

            shared_str = ", ".join(shared[:3]) if shared else "thoughtful product building and AI systems"
            comp_str = ", ".join(complementary[:3]) if complementary else "complementary technical and design perspectives"
            ev = CompatibilityEvaluation(
                compatibility_score=score,
                compatibility_explanation=(
                    f"Strong alignment ({score}% compatibility): You share interest in {shared_str}, "
                    f"while their background brings {comp_str} that complements your current goals."
                ),
                shared_interests=shared[:4] or ["AI agents", "minimalist software"],
                complementary_skills=complementary[:4] or ["systems architecture", "product craft"],
                common_goals=["Building high-trust human-centric tools", "Meaningful 1-on-1 collaboration"],
                preference_alignment="Both value direct, substantive conversations over superficial networking.",
                intent_relevance="Directly relevant to the sender's search criteria and your stated goals.",
            )
            return StructuredAIResponse(data=schema.model_validate(ev.model_dump()), model="mock-v1", protocol="mock")

        if schema_name == "IncomingRerankResult":
            reqs_m = re.search(r"INCOMING_REQUESTS_JSON:\n(\[.*\])", last_user, re.DOTALL)
            inst_m = re.search(r"USER_INSTRUCTION:\s*(.+)", last_user)
            reqs = json.loads(reqs_m.group(1)) if reqs_m else []
            instruction = inst_m.group(1).strip() if inst_m else "custom preference"
            inst_kws = set(extract_keywords(instruction))

            scored_reqs = []
            for r in reqs:
                blob = f"{r.get('sender_name', '')} {r.get('sender_profile_md', '')} {r.get('compatibility_explanation', '')}".lower()
                hits = [k for k in inst_kws if k in blob]
                matches_pref = len(hits) > 0 or not inst_kws
                priority_score = (100 if matches_pref else 0) + len(hits) * 15 + int(r.get("compatibility_score", 75))
                scored_reqs.append((priority_score, matches_pref, hits, r))

            scored_reqs.sort(key=lambda x: x[0], reverse=True)
            ranked_items: list[IncomingRerankItem] = []
            for rank_idx, (_, matches_pref, hits, r) in enumerate(scored_reqs, start=1):
                note = (
                    f"Ranked #{rank_idx} for '{instruction}': matches {', '.join(hits[:3])} (base compatibility {r.get('compatibility_score', 80)}%)."
                    if hits
                    else f"Ranked #{rank_idx}: base compatibility {r.get('compatibility_score', 80)}% (kept visible per NameOne policy)."
                )
                ranked_items.append(
                    IncomingRerankItem(
                        request_id=str(r["id"]),
                        new_rank=rank_idx,
                        matches_preference=matches_pref,
                        custom_note=note,
                    )
                )

            top_names = ", ".join(x[3]["sender_name"] for x in scored_reqs[:3])
            res = IncomingRerankResult(
                summary_response=(
                    f"I re-evaluated and ranked all {len(ranked_items)} incoming request(s) based on your instruction "
                    f"(\"{instruction}\"). Top order: {top_names or 'none'}. All requests remain visible in Incoming Requests."
                ),
                active_filter_label=instruction[:120],
                ranked_items=ranked_items,
            )
            return StructuredAIResponse(data=schema.model_validate(res.model_dump()), model="mock-v1", protocol="mock")

        raise ValueError(f"Unsupported schema in MockLLMProvider: {schema_name}")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Deterministic hashed embedding, dimension-aware so tests match the configured column.

        Raw tokens, canonical stems/synonyms, and domain tags are hashed into separate spaces
        with increasing weight, so the mock behaves like a (weak) semantic model rather than
        pure bag-of-words. It remains fully deterministic for CI.
        """
        from app.agent.text import extract_domains, extract_normalized_terms
        from app.core.config import get_settings

        dim = max(8, get_settings().embedding_dim)
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * dim
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                bucket = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % dim
                vector[bucket] += 1.0
            for term in extract_normalized_terms(text):
                bucket = int.from_bytes(
                    hashlib.sha256(f"c:{term}".encode()).digest()[:4], "big"
                ) % dim
                vector[bucket] += 1.5
            for domain in extract_domains(text):
                bucket = int.from_bytes(
                    hashlib.sha256(f"d:{domain}".encode()).digest()[:4], "big"
                ) % dim
                vector[bucket] += 2.0
            norm = math.sqrt(sum(value * value for value in vector)) or 1
            vectors.append([value / norm for value in vector])
        return vectors

    async def moderate(self, text: str) -> bool:
        return True
