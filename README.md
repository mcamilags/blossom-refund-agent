# Blossom fee refund assistant

An agent that investigates a member's fee refund request and prepares everything for a credit union employee to approve, edit or reject in seconds.

> Work in progress. Sections below are filled in as each part lands.

## Run it

```bash
cp .env.example .env    # then put your ANTHROPIC_API_KEY in .env
docker compose up
```

Open http://localhost:8080. On the first start the API creates the tables and loads the sample cases. Your data stays in a Docker volume and survives restarts.

| Service | What it does |
|---|---|
| `db` | Postgres 16 |
| `api` | Runs the migrations and the seed (both are safe to repeat), then FastAPI. It's only reachable through `web`. |
| `web` | nginx serves the built page and passes `/api` to the API |

Without a key the app still runs, and every check goes to manual review with the reason: "The assistant isn't available right now." `.env` is never copied into an image.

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

## LLM

Claude does three things only: Haiku 5.5 classifies the message, and Sonnet 5.5 quotes the policy rule and drafts the reply. Everything that touches money is Python code with tests. Both steps run through [Strands Agents](https://strandsagents.com) with no tools, so the model can only answer.

**Policy RAG.** The policy is 7 short documents in [`backend/agents/policies/`](backend/agents/policies/). Each one has a single quotable rule; rule 2 is the brief's own example, word for word.
- **Retrieve:** code picks the documents from the facts behind the verdict. For Ana's limit, that's the refund limit and what counts toward it.
- **Augment:** only those documents reach Sonnet's prompt.
- **Verify:** the quote has to match a retrieved rule word for word, or the case goes to manual review.

Retrieval filters on metadata rather than embeddings. With 7 documents, the rule behind a money decision should be deterministic and tested. A vector index (pgvector, or Bedrock Knowledge Bases) is the next step once the corpus grows.

**The demo runs on the Anthropic API.** Put your key in `.env`:

```bash
ANTHROPIC_API_KEY=sk-ant-...
```

**Amazon Bedrock is the production option on AWS**, ready with one setting:

```bash
LLM_PROVIDER=bedrock
```

- It uses the US cross-region inference profiles: `us.anthropic.claude-haiku-5-5` and `us.anthropic.claude-sonnet-5-5`.
- Run it as an IAM user or role that can only invoke models: `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on those two profiles. Never use root keys.
- Enable both models under **Model access** in the Bedrock console first.

**When the model fails, the case goes to Luis with the reason.** Both providers give the same plain reason:

| What happened | What Luis reads |
|---|---|
| No credit, bad key, no access, server error | The assistant isn't available right now. |
| Overloaded or rate limited, after every retry | The assistant is busy right now. Try again in a minute. |
| No answer in time | The assistant took too long to answer. |
| An answer in the wrong shape | The assistant's answer wasn't in the expected format. |

**Retries all happen in one place, the SDK client** (Strands' own retries are off), and they fit inside `LLM_TIMEOUT_S`:

```
attempts × (connect + read) + waits ≤ LLM_TIMEOUT_S
Anthropic: 3 × (3 + 13.67) + 2 × 5   = 60 s   (each wait capped at 5 s, retry-after included)
Bedrock:   3 × (3 + 12.67) + (6 + 7) = 60 s   (botocore backoff plus its retry-after extra)
```

The read timeout is computed from `LLM_TIMEOUT_S` and `LLM_MAX_ATTEMPTS`. A limit too short for the attempts is rejected with an error that names `LLM_TIMEOUT_S`.

## Evals

```bash
uv run python -m evals.run
```

14 cases run through the real model: the refund verdicts, Spanish, injection attempts, messages that aren't refunds and a missing fee. The latest run passed **14/14**. Having Haiku classify instead of Sonnet costs **41% less** per run, with the same pass rate. Details are in [evals/README.md](evals/README.md).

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
