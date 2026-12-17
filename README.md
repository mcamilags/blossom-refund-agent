# Blossom fee refund assistant

An agent that investigates a member's fee refund request and prepares everything for a credit union employee to approve, edit or reject in seconds.

> Work in progress. Sections below are filled in as each part lands.

## Run it

```bash
docker compose up
```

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
