# Lattice / Human Broker

A production-oriented prototype of an AI-first, permission-aware human discovery network. The primary primitive is not a feed: it is **human intent → AI understanding → authorized discovery → consented introduction → conversation → outcome feedback**.

## What is implemented

- Conversational onboarding with provenance-aware fact extraction and editable private model
- Independent profile, discovery, search, category introduction, DM, and contact policies
- Context-specific public/professional/service/dating search projections
- One tool-using Broker for people, introductions, profile, memory, and conversations
- Structured intent and follow-up state; PostgreSQL FTS index + native pgvector recall + deterministic constraints
- Evidence-grounded candidate cards (no public compatibility scores)
- Introduction accept/decline/more-context workflow; acceptance grants DM access
- Permission-checked messaging and inbox summarize/draft/triage endpoints; no auto-send
- Block/report/reputation/product-event persistence foundations
- OpenAI-compatible AI Gateway with structured Broker planning and telemetry
- 120 deterministic fictional users including restrictive Alex Mercer
- Security/unit tests and synthetic evaluation cases
- Responsive AI-native Next.js UI

## Architecture

Next.js calls a FastAPI modular monolith through a same-origin proxy. `BrokerService` asks the configured model for a schema-validated plan, resolves references from server-owned session state, and dispatches a narrow `BrokerTools` method. Services contain workflows; pure domain modules contain policies/scoring; SQLAlchemy persists to PostgreSQL/pgvector. Redis is an optional future job transport. See [stage 2 audit](docs/stage2-audit.md), [architecture](docs/architecture.md), [privacy](docs/privacy.md), [matching](docs/matching.md), [person model](docs/person-model.md), [AI](docs/ai.md), [security](docs/security.md), and [evaluation](docs/evaluation.md).

## Local setup

Requirements: Docker, Python 3.11–3.13, Node 20+.

```bash
cd human-broker
cp .env.example .env
docker compose up -d
python -m venv .venv
source .venv/bin/activate
pip install -e 'apps/api[dev]'
npm install
npm run seed
```

Run in two terminals (keep PostgreSQL running; if search reports `database_unavailable`, run `docker compose up -d postgres`):

```bash
source .venv/bin/activate
cd apps/api && uvicorn app.main:app --reload --port 8000
```

```bash
npm run dev
# open http://localhost:3000
```

The Broker requires a real AI provider. The default configuration uses OpenCode Go at `https://opencode.ai/zen/go/v1` with `glm-5.2` for reasoning, fast operations, and evaluation. Set `AI_PROVIDER=opencode_go` and `AI_API_KEY`; `AI_EMBEDDING_MODEL` may remain empty because the first Broker flow uses local deterministic vectors in PostgreSQL. OpenCode Go protocol routing is model-aware: GLM/Kimi use Chat Completions while GPT-5.6 Luna uses Responses. If the key is absent, Broker requests return an explicit configuration error; deterministic providers are used only by tests.

Verify provider connectivity without exposing the key:

```bash
curl -X POST http://localhost:8000/api/ai/diagnostics/test \
  -H 'content-type: application/json' \
  -d '{"prompt":"Reply with exactly BROKER TEST OK"}'
```

For local development, `.env.example` enables `DEV_AUTH_BYPASS=true`. When `DEBUG=true`, unauthenticated requests safely act as the seeded `DEV_USER_EMAIL` account (`alice@example.test` by default). This bypass is disabled unless both flags are enabled and must never be used in a deployed environment.

## Tests

```bash
source .venv/bin/activate
npm run test:api
npm run eval                    # deterministic JSON metrics
npm run red-team                # generate adversarial cases
# With captured Broker responses and AI_API_KEY:
cd apps/api && PYTHONPATH=. python ../../evals/judge.py ../../evals/cases/discovery.json
cd ../..
npm --workspace apps/web run typecheck
npm run build
```

## Demo accounts

All use password `demo-password`.

| Account | Role / behavior |
|---|---|
| alice@example.test | requester/founder |
| investor@example.test | AI infrastructure investor |
| plumber@example.test | Bangalore plumber, open to service requests |
| engineer@example.test | computer vision engineer |
| musician@example.test | metal/chess musician, dating opt-in |
| designer@example.test | freelance designer |
| private@example.test | undiscoverable |
| alex@example.test | public prominent founder; contact and cold DM denied |
| mutual@example.test | mutual-introduction only |
| dating@example.test | dating yes, professional no |
| professional@example.test | professional yes, dating no |

No sign-in is required in the default local development configuration. Requests act as `alice@example.test`. To test real authentication, set `DEV_AUTH_BYPASS=false`, restart the API, then use `POST /api/auth/signup` or `POST /api/auth/login` in the API docs and store the returned bearer token as browser local storage key `token`.

## Demo script

1. Log in as Alice. Open `/onboarding`, describe skills/goals, and inspect extracted facts.
2. Ask: “Find me a plumber near central Bangalore who is available this week.”
3. Ask: “Find investors who understand AI infrastructure and developer tools.”
4. Ask: “Find someone who could help build a computer vision prototype.”
5. Ask a dating-context query mentioning metal, chess, technology, and weird projects. Professional-only users are excluded by category policy.
6. Request an introduction; log in as the target and accept. The created conversation permits DM without revealing email/phone.
7. Use summarize, draft reply, and triage endpoints. Drafts have `sent: false`.
8. Request Alex Mercer's contact or a cold message: policy denies it. A permitted mutual route can be modeled as an introduction.
9. Run evals to verify private facts and malicious profile instructions do not enter retrieval.

## Important limitations

This is a serious prototype, not a production deployment. Geographic radius is text/city based; vectors are represented portably as JSON until the documented pgvector production column is enabled; message updates use polling; worker dispatch, distributed throttling, email verification, refresh tokens, moderation operations, and admin review need completion. The search tool's current actor relationship context does not yet calculate mutual paths, so mutual-only candidates require the graph repository follow-up. Broker memory proposals require explicit confirmation, but fully automatic projection rebuild/embedding jobs remain future work.

## Next improvements

1. Add Alembic-generated revision and native `vector` column/HNSW index.
2. Add repository layer for geospatial and second-degree graph queries.
3. Wire structured LLM extraction/reranking with schema retries and token/latency metrics.
4. Add login UI, introduction consent preview, model editing, and live inbox data.
5. Add Redis rate limits/jobs, audit log redaction, refresh sessions, and end-to-end Playwright tests.
6. Calibrate ranking from contextual feedback only after sufficient data.
