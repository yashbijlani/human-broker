"""Reciprocal (two-sided) match fit.

The sender-side scorer answers "does this candidate match what the sender asked for?".
This module answers the other half: "does the sender match what the candidate says they
want?" Missing preferences are neutral (55), not a penalty, so sparse profiles keep
working; explicit intent/location mismatches lower the score.
"""

from app.agent.intents import mentioned_intent_kinds, normalize_kind
from app.agent.text import extract_location, prepare_scoring_context, score_candidate_profile


def recipient_fit_score(
    sender: object,
    sender_profile: object,
    recipient: object,
    recipient_profile: object,
    *,
    recipient_structured: dict | None,
    intent_kind: str,
    query_text: str,
) -> dict:
    data = recipient_structured or {}
    prefs_parts = [
        str(x).strip()
        for x in [*(data.get("looking_for") or []), *(data.get("preferences") or [])]
        if str(x).strip()
    ]
    prefs_text = " ".join(prefs_parts).strip()
    if not prefs_text:
        return {
            "score": 55,
            "used_preferences": False,
            "recipient_relevant": None,
            "matched_intents": [],
            "reasons": [],
        }

    sender_structured = getattr(sender_profile, "structured_data", None) or {}
    sender_text = "\n".join(
        x
        for x in [
            str(getattr(sender_profile, "headline", "") or ""),
            str(getattr(sender_profile, "profile_markdown", "") or ""),
        ]
        if x.strip()
    )
    prepared = prepare_scoring_context(
        prefs_text, sender_text=sender_text, sender_structured=sender_structured
    )
    result = score_candidate_profile(
        prefs_text,
        sender_text,
        candidate_structured=sender_structured,
        prepared=prepared,
    )
    relevant = bool(result.get("query_relevant"))
    heuristic = int(result.get("heuristic_score") or 55)
    if relevant:
        score = 62 + min(28, max(0, heuristic - 60))
    else:
        score = max(15, heuristic - 32)

    reasons: list[str] = []
    kind = normalize_kind(intent_kind)
    mentioned = mentioned_intent_kinds(prefs_text)
    if mentioned:
        if kind in mentioned:
            score += 8
            reasons.append(f"recipient_open_to_{kind}")
        else:
            score -= 12
            reasons.append(f"recipient_prefers_{','.join(sorted(mentioned))}")

    sender_data_loc = str(sender_structured.get("location") or "").strip()
    sender_loc = sender_data_loc or extract_location(sender_text)
    prefs_loc = extract_location(prefs_text)
    if prefs_loc and sender_loc:
        same = prefs_loc.lower() in sender_loc.lower() or sender_loc.lower() in prefs_loc.lower()
        if same:
            score += 6
            reasons.append("same_location")
        else:
            score -= 15
            reasons.append("recipient_city_differs")
    elif sender_loc:
        cand_loc = str(data.get("location") or "").strip() or extract_location(
            str(getattr(recipient_profile, "profile_markdown", "") or "")
        )
        remote_pref = str(getattr(recipient, "remote_preference", "") or "").lower()
        prefers_remote = remote_pref == "remote" or any(
            w in prefs_text.lower() for w in ("remote", "anywhere", "online", "worldwide")
        )
        if (
            cand_loc
            and not prefers_remote
            and cand_loc.lower() not in sender_loc.lower()
            and sender_loc.lower() not in cand_loc.lower()
        ):
            score -= 8
            reasons.append("candidate_city_differs")

    if not relevant:
        reasons.append("sender_not_in_recipient_preferences")
    return {
        "score": max(0, min(100, int(round(score)))),
        "used_preferences": True,
        "recipient_relevant": relevant,
        "matched_intents": sorted(mentioned),
        "reasons": reasons,
        "recipient_heuristic": heuristic,
    }


def blended_rank_score(heuristic_score: int, recipient_fit: int) -> int:
    """0.7 sender fit + 0.3 reciprocal fit, both 0-100."""
    return int(round(0.7 * float(heuristic_score) + 0.3 * float(recipient_fit)))
