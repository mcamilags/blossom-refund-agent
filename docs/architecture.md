# Architecture

Two diagrams: where the app runs, and what the agent does with one case.

## 1. System design

```mermaid
flowchart LR
    luis["Luis, in the browser"]

    subgraph aws["AWS: proposed, not deployed"]
        cf["CloudFront"]
        s3["S3: the built page"]
        alb["Load balancer"]
        subgraph ecs["ECS Fargate"]
            api["FastAPI API<br/>agent runs in the background"]
        end
        subgraph rds["RDS PostgreSQL"]
            core[("core schema<br/>the brief's 5 tables")]
            appdb[("app schema<br/>runs, decisions, refund requests, audit")]
        end
        bedrock["Amazon Bedrock<br/>Haiku 5.5 classifies<br/>Sonnet 5.5 writes"]
        secrets["Secrets Manager<br/>database passwords"]
        logs["CloudWatch logs"]
    end

    luis --> cf
    cf --> s3
    cf -- "/api" --> alb --> api
    api -- "agent_reader: SELECT only, read-only sessions" --> core
    api -- "app user: writes only when Luis decides" --> appdb
    api --> bedrock
    secrets -.-> api
    api -.-> logs
```

**What runs today (built):** `docker compose up` starts three containers that match the boxes above:

| Container | Stands in for | What it does |
|---|---|---|
| `web` (nginx) | CloudFront + S3 | Serves the built page and passes `/api` to the API |
| `api` | Load balancer + ECS | Runs the migrations and the seed, then FastAPI |
| `db` (Postgres 16) | RDS | Holds the `core` and `app` schemas |

Locally, the LLM steps call the Anthropic API by default. Bedrock is one setting away (`LLM_PROVIDER=bedrock`), with the same models through cross-region inference profiles.

**Two database users, on purpose:**
- `agent_reader` can only `SELECT` from `core`, and its sessions are read-only, so the agent can't write even if a grant slips (`backend/db/migrations/versions/0001_core_and_app_schemas.py`).
- The app's own user writes to `app`: run progress, and the decision when Luis acts. A refund request is only ever written by `POST /cases/{id}/decision`, never by the agent.

## 2. Agent flow

```mermaid
flowchart TD
    run["Luis clicks Check<br/>POST /cases/id/run"] --> start{"Already running?<br/>unique index on running runs"}
    start -- "yes" --> same["Return the run already going"]
    start -- "no" --> msg{"Member message?"}
    msg -- "none" --> manual
    msg -- "yes" --> classify["1. Classify, Haiku<br/>message escaped as untrusted data"]
    classify -- "LLM failed, too slow or bad shape" --> manual
    classify -- "tries to override the rules" --> manual
    classify -- "unsure" --> manual
    classify -- "not about a fee" --> notref["Not a refund request<br/>verdict: not_refund"]
    classify -- "fee refund" --> inv["2. Investigate, plain Python<br/>read-only queries"]
    inv -- "zero or 2+ fees that week" --> manual
    inv --> verdict["Verdict in Python<br/>refund, exception or decline"]
    verdict --> write["3. Write, Sonnet<br/>two replies and one quoted rule"]
    write -- "LLM failed or too slow,<br/>rule not ours or doesn't fit,<br/>amount that isn't the fee" --> manual
    write --> ready["Ready for Luis<br/>verdict, why, evidence, drafts"]
    manual["Manual review<br/>with the reason in plain words"]
    ready --> decide["Luis approves, edits or rejects<br/>POST /cases/id/decision"]
    manual --> decide
    notref --> decide
    decide --> tx["One transaction, idempotent<br/>decision + refund request + audit event"]
```

Every arrow into **Manual review** is a handoff to Luis: the case stays in his queue with the reason and whatever evidence was found, and he can still reply. If the app restarts mid-run, the run is marked failed at start-up with "The check stopped when the app restarted. Try again." Any unexpected error ends the run as failed with a plain message, never a stack trace.

| Step | Who | Tools / data | Time limit and retries | When it fails |
|---|---|---|---|---|
| Classify | Claude Haiku 5.5 | The conversation's subject and the latest member message only | `LLM_TIMEOUT_S` (60 s) for the whole step, up to `LLM_MAX_ATTEMPTS` (3) with backoff | Manual review with the reason ("The assistant took too long to answer.", etc.) |
| Investigate | Python (`backend/agents/investigate.py`, `rules.py`) | `backend/tools/bank_data.py`: fees from 7 days before the message to its day, the fee's day in `posting_ref` order, fee refunds in the last 12 months, all sub-accounts | Each query has a 5 s statement timeout | Zero or 2+ fees: manual review, naming why |
| Verdict | Python (`rules.decide`) | Same-day deposit after the fee, unpaid balances, refunds used (limit 2), Luis's $50 limit | n/a | n/a: always returns a verdict |
| Write | Claude Sonnet 5.5 | The verdict as JSON facts, the fee's amount, day and account name, and the member's message for tone | Same as Classify | Manual review, with the evidence kept |
| Decide | Python (`backend/api/decisions.py`) | The fee saved in the run, so Luis approves exactly what he saw | One transaction; unique keys settle double clicks | 409 with a plain message |

**What each LLM step gets and must return:**
- **Classify** (`backend/agents/classifier.py`)
  - Gets: the subject and the member's message, wrapped in `<member_message>` with every `<`, `>` and `&` escaped (`backend/agents/llm.py`), so the member can't close the tag and write instructions outside it.
  - Returns a typed answer: `request` (fee_refund or other), `language` (en or es), `injection` (true or false) and `confident` (true or false). It gets no name, no account and no amounts from the database.
- **Write** (`backend/agents/writer.py`)
  - Gets: the decision as `<case_facts>` JSON, plus the member's message for tone only.
  - Returns: `approve` and `reject` drafts, and a `policy_quote`.
  - Code then checks three things:
    - The quote matches one of the rules in `backend/agents/policy.py` word for word.
    - That rule fits the verdict.
    - The drafts mention no dollar amount other than the fee.

  The writer never decides; it can't change the verdict.
