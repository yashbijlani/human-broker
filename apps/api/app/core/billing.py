"""Plan catalog + per-plan caps.

Default price IDs are LIVE. Sandbox IDs are kept as a legacy fallback map so
webhook payloads from the still-active sandbox destination keep mapping to a
plan during transition. Price IDs are env-overridable via PADDLE_PRICE_*
settings (prod currently pins sandbox overrides until the go-live flip).
Allowances come from the pricing plan
(/home/penguin/.opencode/plan/nameone-pricing-tiers.md, not shipped in-repo).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PlanCaps:
    tokens_per_month: int
    searches_per_day: int
    intros_per_day: int


PLAN_CAPS: dict[str, PlanCaps] = {
    "free": PlanCaps(tokens_per_month=3_000_000, searches_per_day=25, intros_per_day=5),
    "starter": PlanCaps(tokens_per_month=4_000_000, searches_per_day=40, intros_per_day=20),
    "plus": PlanCaps(tokens_per_month=9_000_000, searches_per_day=60, intros_per_day=30),
    "premium": PlanCaps(tokens_per_month=6_000_000, searches_per_day=100, intros_per_day=50),
    "team": PlanCaps(tokens_per_month=20_000_000, searches_per_day=100, intros_per_day=100),
}

# Live Paddle price IDs (created 2026-12-30, additive migration from sandbox).
# Monthly always; annual except team.
_DEFAULT_PRICES: dict[str, dict[str, str]] = {
    "starter": {
        "monthly": "pri_01mb3shtcvvst4h4t38600sw7y",
        "annual": "pri_01mb3shtq5cwxh8qzkk33expb4",
    },
    "plus": {
        "monthly": "pri_01mb3shv1gkr1tnbt67v0fweaf",
        "annual": "pri_01mb3shvbppny9zb00rakypexr",
    },
    "premium": {
        "monthly": "pri_01mb3shvp3mgcwdahecw07qb75",
        "annual": "pri_01mb3shw0kmc8akrr1g94s4x13",
    },
    "team": {"monthly": "pri_01mb3shwb0mk7wgwddz6p184c9"},
}

# Legacy sandbox price IDs (created 2026-12-17). Kept only so plan_for_price
# still recognizes sandbox webhook payloads during the transition; price_ids()
# serving (checkout config) uses live defaults unless env overrides pin sandbox.
_SANDBOX_PRICES: dict[str, dict[str, str]] = {
    "starter": {
        "monthly": "pri_01ma9pqkdavys587fm63fqhfaj",
        "annual": "pri_01ma9pqksf95d2x5xgfd8127hx",
    },
    "plus": {
        "monthly": "pri_01m9zxpefsgz0pr8g29jh9hxk9",
        "annual": "pri_01m9zxperrbehsg4f4qfebyzg6",
    },
    "premium": {
        "monthly": "pri_01m9zxpfbp8k9y0msrj985mhgv",
        "annual": "pri_01m9zxpfrtkv698dy2jtw3bpk7",
    },
    "team": {"monthly": "pri_01m9zxpgcqqr0m84jasahxjm47"},
}


def price_ids() -> dict[str, dict[str, str]]:
    """Catalog prices, with PADDLE_PRICE_<PLAN>_<MONTHLY|ANNUAL> env overrides."""
    from app.core.config import get_settings

    settings = get_settings()
    out: dict[str, dict[str, str]] = {}
    for plan, prices in _DEFAULT_PRICES.items():
        entry = dict(prices)
        for cycle in ("monthly", "annual"):
            override = getattr(
                settings, f"paddle_price_{plan}_{cycle}", ""
            )
            if override:
                entry[cycle] = override
        out[plan] = entry
    return out


def plan_for_price(price_id: str | None) -> str | None:
    if not price_id:
        return None
    for plan, prices in price_ids().items():
        if price_id in prices.values():
            return plan
    # Transition fallback: sandbox webhook payloads still map to a plan.
    for plan, prices in _SANDBOX_PRICES.items():
        if price_id in prices.values():
            return plan
    return None


# Subscription states that no longer earn paid caps. The webhook grants a plan only
# on active/trialing and downgrades on canceled; past_due/paused used to keep paid
# caps indefinitely until Paddle eventually canceled, so caps demote here as soon as
# the recorded status leaves the healthy set. A NULL status (operator/test users
# whose plan was set without a subscription) keeps its plan — only an explicit
# unhealthy status demotes.
_INACTIVE_SUBSCRIPTION_STATUSES = frozenset({"past_due", "paused", "canceled", "expired"})


def caps_for_user(user) -> PlanCaps:
    if getattr(user, "subscription_status", None) in _INACTIVE_SUBSCRIPTION_STATUSES:
        return PLAN_CAPS["free"]
    plan = str(getattr(user, "plan", None) or "free").lower()
    return PLAN_CAPS.get(plan, PLAN_CAPS["free"])
