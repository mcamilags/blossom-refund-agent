# Blossom fee refund assistant

An agent that investigates a member's fee refund request and prepares everything for a credit union employee to approve, edit or reject in seconds.

> Work in progress. Sections below are filled in as each part lands.

## Run it

```bash
docker compose up
```

## Database

Two Postgres schemas keep the boundary visible:

| Schema | Tables | Who can use it |
|---|---|---|
| `core` | The brief's tables: `conversations`, `messages`, `accounts`, `sub_accounts`, `transactions` | The app, and the agent **read-only** |
| `app` | `member_profiles`, `agent_runs`, `decisions`, `refund_requests`, `audit_events` | The app only |

The agent connects as `agent_reader`, created by the first migration. It can only `SELECT` from `core`, and its sessions are read-only by default. The refund is written by the app, never by the agent.

Set it up locally:

```bash
cp .env.example .env
```

```bash
docker compose up -d db
```

```bash
uv run alembic upgrade head
```

```bash
uv run python -m db.seed
```

The seed is safe to run again. Besides the brief's rows it adds three cases: Sofía (a clean refund, in Spanish), Dana (a prompt injection) and Priya (her paycheck came after the fee).

Database tests use a separate `blossom_test` database rebuilt on every run. Without Postgres they are skipped locally; in CI they always run.

## Repository

| Folder | What's inside |
|---|---|
| `frontend/` | The review screen (Vite, React, TypeScript, Tailwind, TanStack Query) |
| `backend/api` | FastAPI endpoints |
| `backend/agents` | The agent flow |
| `backend/tools` | Read-only tools the agent uses to query the data |
| `backend/db` | Models, migrations and seed |
| `evals/` | Eval cases and the pass-rate script |
| `tests/` | Backend tests |

## How we work

- `main` is protected: every change lands through a pull request with CI green.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org): `feat:`, `fix:`, `test:`, `docs:`, `chore:`.
- Hooks run on every commit (lint, format, types, secrets) and on every push (tests). Set them up once with `uv run pre-commit install`.
