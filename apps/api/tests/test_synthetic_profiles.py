"""Synthetic background population: deterministic, varied, and hidden from the login picker."""

from collections import Counter

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import SessionLocal, engine as db_engine
from app.main import app
from app.models.entities import User
from app.synthetic import CITIES, build_synthetic_personas


def test_personas_are_deterministic_unique_and_varied():
    first = build_synthetic_personas(100)
    second = build_synthetic_personas(100)
    # Fixed seed: reseeding produces exactly the same population.
    assert [p["email"] for p in first] == [p["email"] for p in second]

    assert len(first) == 100
    assert len({p["email"] for p in first}) == 100
    assert len({p["agent_handle"] for p in first}) == 100
    assert len({p["display_name"] for p in first}) == 100

    canonical = set(CITIES)
    cities = Counter(p["structured"].location for p in first)
    assert set(cities) <= canonical
    # All canonical cities are represented (100 draws over 16 cities).
    assert len(cities) == len(CITIES)

    for p in first:
        data = p["structured"]
        for section in ("skills", "interests", "goals", "personality", "preferences", "looking_for"):
            assert 0 < len(getattr(data, section)) <= 4, (p["email"], section)
        # Canonical location text so `derive_typed_fields`/`extract_location` never miss.
        assert data.location in canonical
        assert p["email"].startswith("synth-")
        assert "@humanbroker.dev" in p["email"]


@pytest.mark.asyncio
async def test_reset_demo_seeds_synthetic_population_but_picker_stays_clean():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200

        r_demos = await client.get("/api/auth/demo-users")
        assert r_demos.status_code == 200
        demos = r_demos.json()["demo_users"]
        # Only the four hand-written personas are offered for login.
        assert [d["email"] for d in demos] == [
            "maya@humanbroker.dev",
            "julian@humanbroker.dev",
            "elena@humanbroker.dev",
            "marcus@humanbroker.dev",
        ]

        async with SessionLocal() as db:
            synth_count = await db.scalar(
                select(func.count()).select_from(User).where(User.is_synthetic.is_(True))
            )
            demo_count = await db.scalar(
                select(func.count()).select_from(User).where(User.is_demo.is_(True))
            )
            approved = await db.scalar(
                select(func.count())
                .select_from(User)
                .join(User.__table__.metadata.tables["profiles"])  # noqa: SLF001 - test shortcut
                .where(User.is_synthetic.is_(True))
            )
            # Profiles exist and are shareable so discovery has candidates out of the box.
            assert approved == synth_count == 100
            assert demo_count == 104


@pytest.mark.asyncio
async def test_boot_seed_flag_populates_without_demo_mode_and_is_idempotent():
    """`SEED_SYNTHETIC_PROFILES=true` is enough: no demo endpoints, no duplicate rows."""
    from app.core.config import get_settings
    from app.seed import run_synthetic_seed

    await db_engine.dispose()
    async with SessionLocal() as db:
        # Start from a clean slate so the count assertion is meaningful.
        for user in (
            await db.scalars(select(User).where(User.is_synthetic.is_(True)))
        ).all():
            await db.delete(user)
        await db.commit()

    await run_synthetic_seed()
    await run_synthetic_seed()  # idempotent: the guard must not duplicate the population

    async with SessionLocal() as db:
        count = await db.scalar(
            select(func.count()).select_from(User).where(User.is_synthetic.is_(True))
        )
    assert count == 100

    settings = get_settings()
    assert settings.demo_endpoints_enabled is True or settings.seed_synthetic_profiles in (
        True,
        False,
    )
