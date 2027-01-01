from datetime import date, datetime, timezone
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.profile_view import build_profile_summary
from app.agent.protocol import ProfileStructuredData
from app.agent.wiki import (
    PersistentWikiStore,
    build_initial_profile_markdown,
    derive_typed_fields,
    format_log_entry,
    sync_fact_ledger,
)
from app.core.database import SessionLocal, create_schema
from app.core.security import hash_password
from app.synthetic import build_synthetic_personas, synthetic_intro_ack
from app.models.entities import AgentMessage, IntroductionRequest, Profile, User

DEMO_PASSWORD = "demo-password"

DEMO_USERS_SPEC = [
    {
        "email": "maya@nameone.dev",
        "display_name": "Maya Lin",
        "agent_name": "Maya's Agent",
        "agent_handle": "maya-agent",
        "headline": "Systems engineer exploring local-first AI agents & personal knowledge tools in SF",
        "summary": (
            "Maya is a systems engineer and former robotics researcher based in San Francisco. "
            "She builds high-reliability backend infrastructure in Rust and Python and is currently "
            "prototyping local-first personal AI agents inspired by Karpathy's LLM Wiki architecture."
        ),
        "profile_approved": False,  # False by default so Maya can demonstrate the first-time profile.md review & approval flow!
        "structured": ProfileStructuredData(
            skills=[
                "Systems engineering in Rust, Python, and distributed systems (7 years)",
                "Former robotics perception & state-estimation researcher",
                "Local-first sync engines, SQLite/PostgreSQL internals, and agent memory pipelines",
            ],
            interests=[
                "Karpathy-style Markdown LLM Wikis and personal knowledge bases",
                "Minimalist software, calm computing, and Vannevar Bush's Memex",
                "Analog modular synthesizers and coastal trail running in Marin",
            ],
            goals=[
                "Co-founding or collaborating on a local-first AI agent & personal memory tool",
                "Meeting a design-minded product builder or frontend architect who cares deeply about typography and calm UX",
            ],
            personality=[
                "Direct, curious, and prototype-driven — prefers showing working code over slide decks",
                "Enjoys small, high-trust 1-on-1 technical and design jam sessions",
            ],
            preferences=[
                "Prefers thoughtful asynchronous messages and concrete project discussions",
            ],
            looking_for=[
                "Product designers, frontend architects, or technical founders exploring human-agent interfaces and calm software",
                "Applied ML researchers working on efficient inference or structured reasoning",
            ],
        ),
        "initial_messages": [
            (
                "user",
                "I'm a systems engineer in SF working with Rust and Python. Lately I've been obsessed with local-first AI agents and Karpathy's Markdown LLM Wiki idea. I'd love to meet a craft-obsessed product designer or frontend architect to jam on calm human-agent interfaces.",
            ),
            (
                "assistant",
                "I've synthesized your background in Rust, Python, and distributed systems along with your focus on local-first AI agents and LLM Wikis into your `profile.md`. Whenever you're ready, ask me to find and connect with design-minded collaborators or founders—you'll be able to review and approve your `profile.md` right before I send your first introduction request.",
            ),
        ],
    },
    {
        "email": "julian@nameone.dev",
        "display_name": "Julian Vance",
        "agent_name": "Julian's Agent",
        "agent_handle": "julian-agent",
        "headline": "Staff Product Designer & UI Architect focused on calm AI interfaces and typography",
        "summary": (
            "Julian is a staff product designer and frontend architect in New York with 8 years of experience "
            "crafting developer tools, design systems, and minimalist AI interfaces in React and TypeScript."
        ),
        "profile_approved": True,
        "structured": ProfileStructuredData(
            skills=[
                "Product design, interaction design, and editorial typography (8 years)",
                "Frontend architecture in React, TypeScript, Tailwind CSS, and design systems",
                "Designing human-in-the-loop AI workflows and spatial/markdown interfaces",
            ],
            interests=[
                "Calm technology, minimalist interfaces, and cybernetics history (Memex, Engelbart)",
                "Personal knowledge tools, Markdown workflows, and agentic UX patterns",
                "Jazz piano, specialty pour-over coffee, and architectural photography",
            ],
            goals=[
                "Partnering with a strong systems/backend AI engineer to co-build a minimal AI-native knowledge or collaboration product",
                "Connecting with technical founders who care about craft and restraint",
            ],
            personality=[
                "Thoughtful, detail-oriented, and allergic to bloated feature creep",
                "Loves deep 1-on-1 product prototyping sessions and clear written thinking",
            ],
            preferences=[
                "Values high-signal introductions with clear context on why both sides complement each other",
            ],
            looking_for=[
                "Systems and AI backend engineers (Rust/Python) interested in co-building calm, local-first or markdown-native AI tools",
            ],
        ),
        "initial_messages": [
            (
                "user",
                "I'm a staff product designer and React/TypeScript architect in NYC. I care deeply about editorial typography, calm technology, and human-agent interaction. I want to partner with a strong systems or AI engineer to build a minimal knowledge tool.",
            ),
            (
                "assistant",
                "I've updated your `profile.md` with your product design and React/TypeScript architecture background, your interest in calm technology and Memex-inspired tools, and your goal of partnering with a systems/AI engineer.",
            ),
        ],
    },
    {
        "email": "elena@nameone.dev",
        "display_name": "Elena Rostova",
        "agent_name": "Elena's Agent",
        "agent_handle": "elena-agent",
        "headline": "Applied ML researcher & founder building open-source edge inference and scientific AI",
        "summary": (
            "Elena holds a PhD in probabilistic machine learning and is building open-source tooling for "
            "structured LLM reasoning and efficient local inference in Rust and PyTorch, based in Berlin.\n\nGender: woman"
        ),
        "profile_approved": True,
        "structured": ProfileStructuredData(
            skills=[
                "PhD in probabilistic machine learning and structured model evaluation",
                "PyTorch, Rust inference optimization, and local model quantization",
                "Building open-source AI developer tools and research benchmarks",
            ],
            interests=[
                "Local-first AI agents, verifiable memory architectures, and scientific computing",
                "Alpine mountaineering, hard sci-fi literature, and chess",
            ],
            goals=[
                "Connecting with systems engineers and founders working on agent memory and local-first AI",
                "Exchanging technical notes on structured LLM outputs and evaluation",
            ],
            personality=[
                "Analytical, warm, and rigorous; enjoys whiteboard discussions on hard systems trade-offs",
            ],
            preferences=[
                "Direct technical conversations with builders and researchers",
            ],
            looking_for=[
                "Systems engineers and founders working on Rust, AI agents, or developer infrastructure",
            ],
        ),
        "initial_messages": [
            (
                "user",
                "I'm an applied ML researcher working on local inference in Rust and PyTorch, and I'm looking to meet systems engineers and founders working on agent memory architectures.",
            ),
            (
                "assistant",
                "Your `profile.md` is up to date and approved for sharing. I've already reached out to Maya Lin's agent since her work on Rust systems and Karpathy-style LLM Wikis strongly aligns with your research.",
            ),
        ],
    },
    {
        "email": "marcus@nameone.dev",
        "display_name": "Marcus Thorne",
        "agent_name": "Marcus's Agent",
        "agent_handle": "marcus-agent",
        "headline": "Seed investor & former dev-tools founder backing agent infrastructure and local-first software",
        "summary": (
            "Marcus is a former observability founder turned seed-stage investor in San Francisco who backs "
            "technical founders building developer tools, database internals, and AI agent protocols."
        ),
        "profile_approved": True,
        "structured": ProfileStructuredData(
            skills=[
                "Founded and scaled a developer infrastructure startup from zero to acquisition",
                "Go-to-market strategy for open-source and developer-first products",
                "Seed-stage investing in AI infrastructure, databases, and agent networks",
            ],
            interests=[
                "Agent-to-agent protocols, database storage engines, and local-first software",
                "Long-distance road cycling and sourdough fermentation",
            ],
            goals=[
                "Meeting early-stage technical founders exploring AI agents, developer tools, or calm productivity software",
            ],
            personality=[
                "Low-ego, pragmatic, and technical — prefers reviewing live prototypes over pitch decks",
            ],
            preferences=[
                "Concise, technical introductions with clear problem statements",
            ],
            looking_for=[
                "Technical founders and product builders exploring early-stage AI agent and developer tool startups",
            ],
        ),
        "initial_messages": [
            (
                "user",
                "I'm a former dev-tools founder and seed investor in SF. I love talking to technical builders exploring local-first software and AI agent infrastructure early on.",
            ),
            (
                "assistant",
                "I've recorded your background and investing focus in `profile.md` and sent an introduction request to Maya Lin's agent.",
            ),
        ],
    },
]


async def seed_demo_data(db: AsyncSession) -> None:
    existing = await db.scalar(select(User).where(User.email == "maya@nameone.dev"))
    if existing:
        return

    pw_hash = hash_password(DEMO_PASSWORD)
    wiki_store = PersistentWikiStore()
    created_users: dict[str, tuple[User, Profile]] = {}

    for spec in DEMO_USERS_SPEC:
        user = User(
            email=spec["email"],
            password_hash=pw_hash,
            display_name=spec["display_name"],
            agent_name=spec["agent_name"],
            agent_handle=spec["agent_handle"],
            is_demo=True,
            email_verified_at=datetime.now(timezone.utc),
            date_of_birth=date(1990, 1, 1),
            adult_attested_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.flush()

        md = build_initial_profile_markdown(
            display_name=spec["display_name"],
            headline=spec["headline"],
            summary=spec["summary"],
            structured=spec["structured"],
        )
        # Seed the fact ledger and derive the typed matching index (location, domains) so
        # freshly seeded profiles rank correctly before the user's first chat.
        seeded_structured = spec["structured"].model_copy(deep=True)
        sync_fact_ledger(seeded_structured)
        derive_typed_fields(
            seeded_structured, md, spec["headline"], spec["summary"]
        )
        log = format_log_entry("init", f"Initialized profile.md for {spec['display_name']}")
        log += format_log_entry("ingest", "Synthesized background, skills, interests, goals, and preferences")
        if spec["profile_approved"]:
            log += format_log_entry("approve", "Approved profile.md for sharing with other agents")

        profile = Profile(
            user_id=user.id,
            display_name=spec["display_name"],
            headline=spec["headline"],
            profile_markdown=md,
            wiki_log=log,
            structured_data=seeded_structured.model_dump(),
            profile_approved=spec["profile_approved"],
            profile_approved_at=datetime.now(timezone.utc) if spec["profile_approved"] else None,
            version=2,
        )
        db.add(profile)

        for role, msg_text in spec["initial_messages"]:
            db.add(
                AgentMessage(
                    user_id=user.id,
                    role=role,
                    content=msg_text,
                    metadata_={"intent": "seed_history", "wiki_updated": role == "assistant"},
                )
            )
            await wiki_store.append_raw_message(user.id, role, msg_text)

        await wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
        created_users[spec["email"]] = (user, profile)

    await db.flush()

    maya_user, maya_profile = created_users["maya@nameone.dev"]
    julian_user, julian_profile = created_users["julian@nameone.dev"]
    elena_user, elena_profile = created_users["elena@nameone.dev"]
    marcus_user, marcus_profile = created_users["marcus@nameone.dev"]

    # Seed two incoming requests for Maya (from Elena and Marcus, ranked by compatibility by maya-agent!)
    # Notice we leave Maya <-> Julian unrequested so the user can test Maya requesting Julian (or Julian requesting Maya) live!
    req1 = IntroductionRequest(
        sender_id=elena_user.id,
        recipient_id=maya_user.id,
        sender_name=elena_user.display_name,
        sender_agent_handle=elena_user.agent_handle,
        recipient_name=maya_user.display_name,
        recipient_agent_handle=maya_user.agent_handle,
        search_intent="Find systems engineers and technical founders working on Rust, local-first AI agents, and structured memory.",
        search_criteria={
            "intent_summary": "Systems engineers working on Rust and AI agent memory architectures",
            "keywords": ["rust", "systems", "agents", "memory", "local-first"],
            "desired_skills": ["Rust", "distributed systems", "agent memory"],
            "desired_interests": ["local-first AI", "verifiable memory"],
            "desired_goals": ["research & engineering collaboration"],
        },
        sender_profile_md=elena_profile.profile_markdown,
        sender_profile_summary=build_profile_summary(
            elena_profile.profile_markdown, elena_profile.hidden_sections, elena_user.display_name, elena_profile.headline
        ),
        sender_reason=(
            "Elena is optimizing local model inference in Rust and researching verifiable agent memory, "
            "which strongly complements Maya's systems engineering work on Karpathy-style LLM Wikis."
        ),
        sender_match_score=93,
        compatibility_score=92,
        compatibility_explanation=(
            "High technical synergy (92%): You both work deeply in Rust and local-first AI agent architectures. "
            "Elena brings PhD-level ML & local quantization expertise while you bring distributed systems and "
            "LLM Wiki memory infrastructure—making this a high-signal peer connection."
        ),
        compatibility_breakdown={
            "shared_interests": ["Local-first AI agents", "Rust systems", "Agent memory architectures"],
            "complementary_skills": ["Elena's local ML inference & quantization", "Maya's distributed systems & sync engines"],
            "common_goals": ["Building reliable, local-first agent infrastructure"],
            "preference_alignment": "Both prefer concrete, prototype-driven 1-on-1 technical discussions.",
            "intent_relevance": "Directly matches your interest in meeting applied ML researchers working on efficient inference.",
        },
        agent_rank=1,
        matches_active_filter=True,
        status="pending",
    )

    req2 = IntroductionRequest(
        sender_id=marcus_user.id,
        recipient_id=maya_user.id,
        sender_name=marcus_user.display_name,
        sender_agent_handle=marcus_user.agent_handle,
        recipient_name=maya_user.display_name,
        recipient_agent_handle=maya_user.agent_handle,
        search_intent="Meet technical builders in SF exploring local-first software and AI agent infrastructure.",
        search_criteria={
            "intent_summary": "Technical founders in SF exploring local-first software and AI agents",
            "keywords": ["local-first", "agents", "founder", "infrastructure", "sf"],
            "desired_skills": ["systems engineering", "founder"],
            "desired_interests": ["agent protocols", "database internals"],
            "desired_goals": ["early-stage startup exploration"],
        },
        sender_profile_md=marcus_profile.profile_markdown,
        sender_profile_summary=build_profile_summary(
            marcus_profile.profile_markdown, marcus_profile.hidden_sections, marcus_user.display_name, marcus_profile.headline
        ),
        sender_reason=(
            "Maya is prototyping local-first AI agents in San Francisco with a strong systems background, "
            "fitting Marcus's focus on backing developer-first and agent infrastructure founders."
        ),
        sender_match_score=84,
        compatibility_score=79,
        compatibility_explanation=(
            "Good strategic fit (79%): Marcus is a former dev-tools founder and seed investor in SF who "
            "shares your interest in local-first software and database internals. While your primary goal right now "
            "is finding a product/design co-builder rather than fundraising, his experience scaling developer tools "
            "makes him a useful connection."
        ),
        compatibility_breakdown={
            "shared_interests": ["Local-first software", "Database internals", "Agent protocols"],
            "complementary_skills": ["Developer tools go-to-market & founder experience", "Seed-stage advising"],
            "common_goals": ["Exploring early-stage local-first AI agent startups in SF"],
            "preference_alignment": "Both dislike hype decks and prefer reviewing working prototypes.",
            "intent_relevance": "Relevant to your early-stage startup exploration, though ranked below direct co-builders.",
        },
        agent_rank=2,
        matches_active_filter=True,
        status="pending",
    )

    # Also seed one incoming request for Julian from Elena so Julian's inbox has an initial item too
    req3 = IntroductionRequest(
        sender_id=elena_user.id,
        recipient_id=julian_user.id,
        sender_name=elena_user.display_name,
        sender_agent_handle=elena_user.agent_handle,
        recipient_name=julian_user.display_name,
        recipient_agent_handle=julian_user.agent_handle,
        search_intent="Connect with product designers exploring interfaces for local AI and scientific tools.",
        search_criteria={
            "intent_summary": "Designers exploring calm interfaces for AI and reasoning tools",
            "keywords": ["design", "interfaces", "ai", "markdown"],
        },
        sender_profile_md=elena_profile.profile_markdown,
        sender_profile_summary=build_profile_summary(
            elena_profile.profile_markdown, elena_profile.hidden_sections, elena_user.display_name, elena_profile.headline
        ),
        sender_reason=(
            "Julian's work on human-in-the-loop AI workflows and Markdown interfaces aligns with Elena's open-source local AI tooling."
        ),
        sender_match_score=85,
        compatibility_score=84,
        compatibility_explanation=(
            "Solid alignment (84%): Elena is building open-source local AI and Rust/PyTorch inference tools "
            "and values thoughtful interfaces for scientific computing. Good match if you want to explore ML research tooling."
        ),
        compatibility_breakdown={
            "shared_interests": ["Local AI tools", "Structured reasoning workflows"],
            "complementary_skills": ["Elena's ML research & Rust inference", "Julian's UI architecture & interaction design"],
            "common_goals": ["Building thoughtful, high-signal AI software"],
            "preference_alignment": "Both appreciate rigorous written communication.",
            "intent_relevance": "Relevant to your goal of partnering with strong technical AI builders.",
        },
        agent_rank=1,
        matches_active_filter=True,
        status="pending",
    )

    db.add_all([req1, req2, req3])
    await db.commit()


async def purge_demo_users(db: AsyncSession) -> None:
    """Remove seeded demo accounts only. Real users are never touched."""
    demo_users = (await db.scalars(select(User).where(User.is_demo.is_(True)))).all()
    for user in demo_users:
        await db.delete(user)
    await db.commit()


async def seed_synthetic_profiles(db: AsyncSession, count: int = 100) -> None:
    """Seed the synthetic background population for demo environments.

    Same lifecycle as the four demo personas (`is_demo=True`, wiped by `reset-demo`) but
    flagged `is_synthetic` so the login picker stays clean. Idempotent: an existing
    synthetic population is left alone.
    """
    existing = await db.scalar(select(User).where(User.email == "synth-000@nameone.dev"))
    if existing:
        return

    pw_hash = hash_password(DEMO_PASSWORD)
    wiki_store = PersistentWikiStore()
    personas = build_synthetic_personas(count)

    for spec in personas:
        user = User(
            email=spec["email"],
            password_hash=pw_hash,
            display_name=spec["display_name"],
            agent_name=spec["agent_name"],
            agent_handle=spec["agent_handle"],
            is_demo=True,
            is_synthetic=True,
            dating_open=True,
            email_verified_at=datetime.now(timezone.utc),
            date_of_birth=date(1990, 1, 1),
            adult_attested_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.flush()

        structured = spec["structured"].model_copy(deep=True)
        md = build_initial_profile_markdown(
            display_name=spec["display_name"],
            headline=spec["headline"],
            summary=spec["summary"],
            structured=structured,
        )
        # Mirror the demo-seed order: markdown first (before the fact ledger is synced
        # onto the structured data), then ledger + typed fields for the stored copy.
        sync_fact_ledger(structured)
        derive_typed_fields(structured, md, spec["headline"], spec["summary"])
        log = format_log_entry("init", f"Initialized profile.md for {spec['display_name']}")
        log += format_log_entry("ingest", "Synthesized background, skills, interests, goals, and preferences")
        log += format_log_entry("approve", "Approved profile.md for sharing with other agents")

        profile = Profile(
            user_id=user.id,
            display_name=spec["display_name"],
            headline=spec["headline"],
            profile_markdown=md,
            wiki_log=log,
            structured_data=structured.model_dump(),
            profile_approved=True,
            profile_approved_at=datetime.now(timezone.utc),
            version=2,
        )
        db.add(profile)

        user_message = spec["intro_user"]
        assistant_message = synthetic_intro_ack(spec["display_name"])
        for role, msg_text in (("user", user_message), ("assistant", assistant_message)):
            db.add(
                AgentMessage(
                    user_id=user.id,
                    role=role,
                    content=msg_text,
                    metadata_={"intent": "seed_history", "wiki_updated": role == "assistant"},
                )
            )
            await wiki_store.append_raw_message(user.id, role, msg_text)

        await wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)

    await db.commit()


async def run_seed(force_reset: bool = False) -> None:
    await create_schema()
    async with SessionLocal() as session:
        if force_reset:
            await purge_demo_users(session)
        await seed_demo_data(session)
        await seed_synthetic_profiles(session)


async def run_synthetic_seed() -> None:
    """Idempotently add the synthetic discovery population to a database that lacks it.

    Separate from `run_seed` because production runs with `DEMO_MODE=false`: there is no
    account picker and no reset endpoint, only other agents to discover.
    """
    await create_schema()
    async with SessionLocal() as session:
        try:
            await seed_synthetic_profiles(session)
        except IntegrityError:
            # Two instances booted together: the rows the winner committed are the ones we want.
            await session.rollback()
