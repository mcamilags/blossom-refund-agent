# Blossom fee refund assistant

A credit union member writes "My paycheck came the same day. Can you refund this?". An agent investigates: it reads the conversation, finds the fee, replays the day in posting order, counts past refunds and checks the policy. Then it hands Luis, the employee, one page with the verdict, the evidence, the quoted rule and two reply drafts. Luis approves, edits or rejects in seconds. The refund itself is a separate, idempotent action that only Luis can trigger.

**Demo video (2:23, with captions):** [docs/demo.mp4](docs/demo.mp4). From `docker compose up` to Luis approving Ana's refund, a request in Spanish, a prompt injection stopped, and a case handed to a person. Recorded with Playwright on the real stack and the real model.

![System design](docs/diagrams/1-system-design.svg)

## Quick start

```bash
cp .env.example .env        # add ANTHROPIC_API_KEY
docker compose up
```

Open http://localhost:8080. The API runs the migrations and an idempotent seed on start. Data lives in a Docker volume and survives restarts. Without a key the app still runs, and every check goes to manual review with the reason shown.

| Service | Image | Role |
|---|---|---|
| `web` | nginx + Vite build | Serves the page and proxies `/api` to the API. It overwrites `X-Forwarded-For` with the client IP. |
| `api` | Python 3.12 (uv) | FastAPI. Agent runs execute as background tasks. |
| `db` | Postgres 16 | `core` schema (the brief's tables) and `app` schema (runs, decisions, audit) |

## Design principles

1. **Money is code, language is the model.** Everything that decides a refund is deterministic Python with unit tests: posting order, fee identification, refund count, good standing and the approval limit. Claude only classifies the message, quotes a rule and drafts replies.
2. **The agent can't write.** It reads through a Postgres role with `SELECT` on `core` only and `default_transaction_read_only = on`. The refund is written by the API, in one transaction, when Luis decides.
3. **When in doubt, hand off.** A timeout, a malformed answer, an injection attempt, an ambiguous fee or a missing transaction all stop the flow. The case goes to Luis as manual review, with the reason in plain words and whatever evidence was found.
4. **Show the work.** Luis sees the day's transactions in processing order, the past refunds, the quoted rule and a history of who did what and why.

## How the agent works

```
POST /cases/{id}/run → 202 → background task
  1. classify   Claude Haiku 5.5  → {request, language, injection, confident}
  2. investigate  Python, read-only → fee, the day in posting_ref order, refunds (12 mo), balances
  3. decide     Python            → refund | exception | decline | manual | not_refund
  4. write      Claude Sonnet 5.5 → approve/reject drafts + one quoted rule (verified)
Luis → POST /cases/{id}/decision (Idempotency-Key) → decision + refund request + audit, one transaction
```

![Agent flow at a glance](docs/diagrams/0-agent-flow-at-a-glance.svg)

Sequence diagrams, state machines and the full flow with every fallback are in [docs/architecture.md](docs/architecture.md).

| Concern | How it's handled |
|---|---|
| Ordering trap (bill posts before the paycheck) | The day is replayed by `posting_ref`, not `date` |
| Message on the 15th, fee on the 14th | Fees are searched from 7 days before the message up to the message date |
| Several accounts and sub-accounts | Every query works on the member's sub-accounts |
| Zero or 2+ candidate fees | Manual review: "We found 2 fees that week and couldn't tell which one the member means." An amount in the message narrows the candidates only when it matches one of them. |
| Prompt injection | Input escaped inside a tag, the classifier flags steering, the writer gets the verdict as data, and neither model has tools |
| Hallucinated policy | The quote must match a retrieved rule word for word |
| Hallucinated amounts | The drafts may mention only the fee amount |
| LLM outage or slowness | One retry layer with capped backoff that fits inside `LLM_TIMEOUT_S`, then manual review |
| Double click, two tabs, network retry | `Idempotency-Key` plus unique constraints: one decision, at most one refund |
| Two runs at once | Partial unique index: at most one `running` run per conversation |
| Crash mid-run | Runs left `running` are marked failed on startup, with a reason Luis can read |
| A run that never finishes, a burst of clicks, the database down | A stalled run shows as failed and never blocks a new one; the pool fails fast with a 503 and `Retry-After`; the screen keeps the queue and says what happened, never a blank page |

### Beyond the brief

| Bonus | Where |
|---|---|
| Jev (TypeSafe System One) | A second look at each message, in parallel with Haiku: either can flag an injection, a sure disagreement goes to manual review, and it can stop the flow but never act. Off without `TYPESAFE_API_KEY` (`agents/jev.py`, decision 15) |
| Evals and feedback loop | 14 written cases, plus every draft Luis edits or rejects, on the next run (`evals/`) |
| Policy RAG | 7 policy documents; the quoted rule is verified word for word |
| Audit | Who, when, what and why for every run and decision, shown as History |
| Observability | JSON logs with a request id that follows the run; latency and tokens per step |
| Personal data | No names or accounts in prompts; long numbers a member types are masked to their last 4; logs carry ids only |
| Model per step and cost | Haiku classifies, Sonnet writes (41% cheaper); "This check cost $0.0033" under each result; why caching is off is in decision 4 |
| Customer's language | Spanish or English, same tone |
| MCP | The read-only tools as an MCP server (`tools/mcp_server.py`) |
| End-to-end tests | Playwright: the happy path, an injection, the API down and a failed check, in CI |
| Not done | Streaming is polling every 400 ms, not SSE; no public deployment, so no API key is exposed to outside traffic |

### Policy RAG

The policy is 7 short documents in [`backend/agents/policies/`](backend/agents/policies/). Each one holds a single quotable rule. Rule 2 is the brief's own example, word for word.
- **Retrieve:** code selects documents from the facts behind the verdict. Ana is over the limit, so she gets the refund limit and what counts toward it.
- **Augment:** only those documents reach the writer.
- **Verify:** the quote must match a retrieved rule word for word.

Retrieval filters on metadata instead of using embeddings: with 7 documents and a money decision, the rule must be deterministic and testable. Upgrade path: pgvector or Bedrock Knowledge Bases, keeping the exact-quote check.

### Model per step

| Step | Model | Why |
|---|---|---|
| Classify | Claude Haiku 5.5 | Short, structured, high volume. Same accuracy as Sonnet on the evals for about 1/16 of the cost. |
| Write | Claude Sonnet 5.5 | Tone, Spanish and English, exact quoting |

Measured on the eval set: **14/14 either way**, and the run costs **41% less** with Haiku classifying. Details are in [evals/README.md](evals/README.md).

## Evals

```bash
uv run python -m evals.run
```

14 cases through the real flow and the real model:
- the seeded conversations: Ana, Sofía in Spanish, Dana's injection, Priya's decline, a missing transaction and two messages that aren't refunds;
- seven new messages from the same members: Spanish variants, injections disguised as a system note or written in Spanish, an off-topic question, and a fee outside the search window.

A manual review only passes when it's for the expected reason. The evals caught one regression during development: the writer started copying the markdown `>` with the rule.

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | Checks the database. Answers 503 with a plain message when it's down. |
| GET | `/cases` | The queue, newest first. Closed conversations are excluded. |
| GET | `/cases/{id}` | Case detail: verdict, evidence, drafts, decision, history |
| POST | `/cases/{id}/run` | 202. Starts the agent. Returns the run in progress if there is one. |
| POST | `/cases/{id}/decision` | `approve` / `edit` / `reject`. Idempotent. 409 on a reused key with different details. |

The responses match [`frontend/src/api/types.ts`](frontend/src/api/types.ts) exactly. Input is validated with Pydantic (`extra=forbid`, length limits). Every error is a JSON `{"error": "..."}` in plain words and never a stack trace. The rate limit is a token bucket of 300 requests per minute per client IP.

## Data

| Schema | Tables | Access |
|---|---|---|
| `core` | `conversations`, `messages`, `accounts`, `sub_accounts`, `transactions`: the brief's columns, unchanged | The app, and `agent_reader` (read-only) |
| `app` | `member_profiles`, `agent_runs`, `decisions`, `refund_requests`, `audit_events` | The app only |

Money is `NUMERIC(12,2)` in the database and `Decimal` in Python. The seed adds three members besides the brief's: Sofía (a clean refund, in Spanish), Dana (an injection) and Priya (her paycheck came after the fee).

## Development

```bash
uv sync                                  # Python 3.12, locked dependencies
npm --prefix frontend ci
docker compose up -d db
uv run alembic upgrade head && uv run python -m db.seed
uv run uvicorn api.main:app --reload     # :8000
npm --prefix frontend run dev            # :5173, proxies /api
```

| Check | Command |
|---|---|
| Backend tests (184) | `uv run pytest` (database tests use `blossom_test`, rebuilt from the migrations) |
| Frontend tests | `npm --prefix frontend test` |
| End-to-end tests (Playwright: happy path and failures, no backend needed) | `npm --prefix frontend run e2e` |
| The read-only tools as an MCP server (stdio), e.g. for Claude Code: `claude mcp add blossom -- uv run --directory backend python -m tools.mcp_server` | `uv run --directory backend python -m tools.mcp_server` |
| Lint, format, types | `uv run pre-commit run --all-files` (ruff, mypy, ESLint, Prettier, tsc, private key check) |

CI runs the same checks on every pull request. `main` is protected, and commits follow Conventional Commits.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic` (demo) or `bedrock` (AWS) |
| `ANTHROPIC_API_KEY` | none | Needed for `anthropic` |
| `AWS_REGION` | `us-east-1` | Bedrock uses the `us.anthropic.*` inference profiles |
| `LLM_TIMEOUT_S` / `LLM_MAX_ATTEMPTS` | 60 / 3 | Time limit per LLM step, retries included |
| `API_REQUESTS_PER_MINUTE` | 300 | Rate limit per client IP |
| `DATABASE_URL` / `AGENT_DATABASE_URL` | local Postgres | The app role and the read-only agent role |

Secrets come only from the environment. `.env` is git-ignored and never copied into an image.

## Repository

```
backend/
  api/        FastAPI app: routes, schemas, plain-language presentation, rate limit
  agents/     flow, classifier, writer, rules (money logic), policy corpus + retrieval
  tools/      read-only queries the agent uses (frozen dataclasses)
  db/         models, Alembic migrations, seed, settings
frontend/     Vite + React + TypeScript + Tailwind + TanStack Query
evals/        eval cases and runner
tests/        mirrors backend/ (agents, api, db, tools) plus evals
docs/         architecture, diagrams, decision log
```

## Decisions and limits

Why each technology and trade-off was chosen, and what comes next, is in [docs/decisions.md](docs/decisions.md). Short version of the known limits:
- There's no login: the staff name is fixed as Luis.
- A refund request is saved as `pending`, and nothing posts it to the core yet.
- Fraud history isn't in the brief's tables, so that check shows "Fraud not checked" and doesn't block.
- The rate limit lives in memory, which fits a single process.
