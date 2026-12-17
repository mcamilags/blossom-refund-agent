# CLAUDE.md

Fee refund assistant for a credit union. An agent investigates a member's refund request and prepares a single review page for a staff member (Luis), who approves, edits or rejects it. Design rationale: `docs/decisions.md`. Diagrams: `docs/architecture.md`.

## Invariants (don't break these)

- **Money logic is deterministic Python with tests** (`backend/agents/rules.py`): posting order by `posting_ref`, fee identification, refunds in the last 12 months, good standing, and the US$50 staff limit. Never move these into a prompt.
- **The LLM only classifies, quotes and drafts.** Each call returns a Pydantic model. Code checks the quote (exact match against a retrieved policy document) and the amounts (only the fee).
- **The agent is read-only.** It queries `core` as `agent_reader` (`SELECT` only, read-only sessions). Only the API writes, to `app`.
- **The refund is one explicit, idempotent action** by staff: `POST /cases/{id}/decision` with an `Idempotency-Key`, one transaction, enforced by unique constraints.
- **Any doubt or failure means manual review with a plain reason**: an LLM timeout or error, a bad shape, an injection, 0 or 2+ candidate fees, no transactions.
- **`frontend/src/api/types.ts` is the API contract.** `backend/api/schemas.py` mirrors it field for field.
- No internal ids, jargon or stack traces in anything the user sees. No more personal data in prompts or logs than the step needs.

## Domain facts

- The order within a day comes from `posting_ref` (`YYYYMMDD-order`), not `date`.
- The fee search window runs from 7 calendar days before the message to the message date, inclusive.
- A refund counts toward the limit whatever the fee type and whichever of the member's sub-accounts it was on. The limit is 2 per 12 months.
- Good standing: no sub-account with `available < 0`. Fraud history isn't in the data, so that check is `unknown` and doesn't block.
- Verdicts: `refund`, `exception` (a good reason, but over the limit: staff decide), `decline`, `manual`, `not_refund`.
- `core` tables keep the brief's exact columns. Add rows in the seed, never columns.

## Layout

```
backend/api      FastAPI routes, schemas, present.py (plain-language mapping), rate limit
backend/agents   flow.py (pipeline), classifier.py (Haiku), writer.py (Sonnet), rules.py,
                 policy.py + policies/*.md (RAG corpus), llm.py (providers, retries, timeouts)
backend/tools    read-only queries, returning frozen dataclasses
backend/db       models, Alembic migrations, seed, settings
frontend/        Vite + React + TS + Tailwind + TanStack Query
evals/           cases.py, run.py (real model, rolled-back transaction)
tests/           mirrors backend/ and evals/
```

## Commands

```bash
docker compose up                         # whole stack on :8080
uv run pytest                             # backend; DB tests use <db>_test, rebuilt from migrations
npm --prefix frontend test                # Vitest
npm --prefix frontend run e2e             # Playwright on the sample cases and a cut network
uv run pre-commit run --all-files         # ruff, mypy, ESLint, Prettier, tsc, private key check
uv run python -m evals.run                # evals against the real model (costs cents)
uv run alembic revision -m "..."          # new migration; never edit an applied one
```

## Conventions

- One branch per change (`feat/`, `fix/`, `docs/`, `chore/`, `refactor/`), merged through a PR with CI green. Never push to `main`.
- Conventional Commits, one logical change each, with the why in the body.
- Write a failing test first for any bug or rule. Run the full suite before calling something done.
- Money is `NUMERIC(12,2)` / `Decimal`, never float in the backend.
- Every LLM and database call has a timeout. Secrets come only from the environment (`.env.example` lists them).
- Known limits are marked `shortcut: <limit>, <when to upgrade>` in the code.
- UI: Navy `#001D3D`, Clay `#EFEEED`, Terracotta `#DC634B`, White. Minimal, plain copy, subtle motion.
