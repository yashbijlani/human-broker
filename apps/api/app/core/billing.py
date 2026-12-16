"""Plan catalog + per-plan caps (billing slice, Paddle sandbox IDs as defaults).

Price IDs are env-overridable via the PADDLE_PRICE_* settings so live IDs can be
swapped in without code changes. Allowances come from the pricing plan
(/home/penguin/.opencode/plan/nameone-pricing-tiers.md, not shipped in-repo).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PlanCaps:
    tokens_per_month: int
    searches_per_day: int
    intros_per_day: int


PLAN_CAPS: dict[str, PlanCaps] = {
    "free": PlanCaps(tokens_per_month=3_000_000, searches_per_day=20, intros_per_day=10),
    "starter": PlanCaps(tokens_per_month=4_000_000, searches_per_day=40, intros_per_day=20),
    "plus": PlanCaps(tokens_per_month=9_000_000, searches_per_day=60, intros_per_day=30),
    "premium": PlanCaps(tokens_per_month=6_000_000, searches_per_day=100, intros_per_day=50),
    "team": PlanCaps(tokens_per_month=20_000_000, searches_per_day=100, intros_per_day=100),
}

# Paddle sandbox price IDs (created 2026-12-17). Monthly always; annual except team.
_SANDBOX_PRICES: dict[str, dict[str, str]] = {
    "starter": {
        "monthly": "pri_01m9zxpcvwcs0svvkqcs7pd9ry",
        "annual": "pri_01m9zxpd56zkgajhdzfd1r4tae",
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
    for plan, prices in _SANDBOX_PRICES.items():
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
    return None


def caps_for_user(user) -> PlanCaps:
    plan = str(getattr(user, "plan", None) or "free").lower()
    return PLAN_CAPS.get(plan, PLAN_CAPS["free"])
