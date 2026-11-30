"""Rebuild the human-readable wiki mirror from Postgres (the source of truth)."""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import select  # noqa: E402

from app.agent.wiki import PersistentWikiStore  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.entities import Profile, User  # noqa: E402


async def rebuild(email: str | None = None) -> None:
    store = PersistentWikiStore()
    async with SessionLocal() as session:
        query = select(Profile, User).join(User, User.id == Profile.user_id)
        if email:
            query = query.where(User.email == email.lower().strip())
        rows = (await session.execute(query)).all()

        if not rows:
            print("No profiles matched.")
            return

        for profile, user in rows:
            store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
            print(f"rebuilt {user.email:<32} v{profile.version}")

    print(f"\n{len(rows)} profile(s) mirrored to {store.user_dir('.').parent}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", default=None, help="Only rebuild one account")
    args = parser.parse_args()
    asyncio.run(rebuild(args.email))
