# Decision log

Each entry gives the context, what we chose, what we turned down and when to revisit it. Newest decisions go at the bottom.

## 1. A fixed workflow, not an autonomous agent loop

**Context.** The task always runs the same steps: read the message, find the fee, apply the policy, write the reply.

**Decision.** A sequential workflow (`agents/flow.py`): classify, then investigate, then decide, then write. Code controls the order, and the model never chooses which tool to call.

**Rejected.** A tool-calling agent loop, where the model decides to call `get_transactions` and the rest. It adds non-determinism, extra latency and a larger attack surface for prompt injection, and buys nothing when the path is known in advance.

**Revisit when** requests become open-ended, for example a member asking several unrelated things in one message.

## 2. Money is deterministic code; the LLM handles language

**Context.** A wrong refund is a financial and compliance problem. LLM output varies from run to run.

**Decision.** Posting order, fee identification, refund count, good standing and the approval limit are pure functions in `agents/rules.py`, with unit tests. The LLM does three narrow jobs: classify, quote and draft. Each has a typed output contract.

**Consequence.** Verdicts are reproducible and testable without a model. The LLM can only change wording, and code checks even that: the quote must be exact and the only amount allowed is the fee.

## 3. Strands Agents, structured output, no tools; Anthropic API by default, Bedrock for production

**Decision.**
- Strands wraps both providers behind one interface, so `LLM_PROVIDER` switches between the Anthropic API (the demo: fast setup) and Amazon Bedrock (production on AWS: IAM, no keys, VPC endpoints).
- Every call asks for a Pydantic model as structured output.
- Neither agent has tools.

**Rejected.** Raw SDK calls per provider, which would mean two code paths. Forced tool use for JSON, which some newer models reject.

## 4. A model per step, measured

**Decision.** Claude Haiku 5.5 classifies and Claude Sonnet 5.5 writes.

**Evidence.** The same 14 evals pass with either classifier, and the run costs 41% less with Haiku (`evals/README.md`). Sonnet stays where quality is visible to the member: tone, two languages and exact quoting.

**Revisit** on every model release: rerun the evals with `ANTHROPIC_CLASSIFIER_MODEL_ID`.

**Cost per case.** Each run stores its tokens per step; `agents/cost.py` prices them (one table shared with the evals) and Luis sees "This check cost $0.0033" under the result. The last eval run: US$0.0467 for 14 cases.

**Prompt caching: not yet, on purpose.** Haiku and Sonnet 5.5 cache prefixes from 512 tokens, so the writer's system prompt would qualify. But a cache entry lives 5 minutes and writing it costs 1.25x the input price: at one case every few minutes most calls would pay the write and never read it. Turn it on when the queue is busy enough that the same prompt runs more than once in 5 minutes, and check `cache_read_input_tokens` to confirm the hits.

## 5. One retry layer, with a time budget

**Context.** Retries in both Strands and the SDK multiply, and a step could hang for minutes.

**Decision.**
- Strands' retries are off, and the SDK client retries with capped exponential backoff.
- The read timeout is derived from `LLM_TIMEOUT_S` and `LLM_MAX_ATTEMPTS`, so attempts × (connect + read) + waits ≤ the budget (`agents/llm.py`). A configuration that can't fit is rejected when the model client is built, with an error that names `LLM_TIMEOUT_S`.
- Every failure becomes `LLMStepError` with one of four plain reasons. The flow turns it into manual review.

## 6. Postgres: two schemas, two roles, the brief's tables untouched

**Decision.**
- `core` holds the brief's five tables with their exact columns. `app` holds what the app owns.
- The agent connects as `agent_reader`, with `SELECT` on `core` only, `default_transaction_read_only = on` and a 5 s `statement_timeout`.
- Money is `NUMERIC(12,2)` / `Decimal`.

**Rejected.** One role for everything: one missed `WHERE` in agent code and the agent could write.

**Consequence.** "The agent only reads" is enforced by the database, not by convention, and tested in `tests/db/test_agent_db_user.py`.

## 7. Async runs: background task plus polling

**Context.** A run takes 5 to 10 s. The UI should show progress step by step.

**Decision.**
- `POST /run` inserts the run and returns 202. A FastAPI `BackgroundTask` executes the flow and saves the steps as it goes, and the page polls every 400 ms while the run is going.
- A partial unique index (`WHERE status = 'running'`) allows at most one running run per conversation.
- On startup, runs left `running` are marked failed.

**Rejected for now.**
- SSE or WebSockets: they need connection state, and behind a load balancer they need sticky sessions or a pub/sub layer.
- A queue (SQS or Celery) with workers: another service to run for a few runs a minute.

**Revisit when** volume grows or runs must survive a deploy. The step is SQS plus a worker service. The `agent_runs` table already works as the job record.

## 8. Idempotency enforced by the database

**Decision.** `POST /decision` needs an `Idempotency-Key`. One transaction writes `decisions`, `refund_requests` and `audit_events`.
- Unique constraints on `decisions.conversation_id`, `decisions.idempotency_key`, `refund_requests.decision_id` and `refund_requests.fee_transaction_id` settle every race.
- A retry with the same key gets the first result back. The same key with different content gets a 409.

**Rejected.** Application locks or a check-then-insert sequence: both are racy across processes.

## 9. Snapshot the evidence; derive the case state

**Decision.**
- The run's result stores the fee, the day's postings, the refunds and the balances the agent saw. The refund uses those ids, so Luis approves exactly what he saw.
- The case state (new, checking, ready, manual, done) isn't stored. It's computed from the latest run and the decision, so it can never drift out of sync.

## 10. Policy RAG with retrieval by metadata

**Decision.** Seven markdown documents, one quotable rule each. Code retrieves them by the keys behind the verdict (`writer.applicable_rules`). Only those documents reach the prompt, and the quote is verified against them word for word.

**Rejected for now.** Embeddings with a vector store. With 7 documents it adds infrastructure and non-determinism to the one choice that justifies money, without improving accuracy.

**Revisit when** the corpus passes a dozen documents or staff ask free-form policy questions. Then: pgvector in the same Postgres, or Bedrock Knowledge Bases, with hybrid search, keeping the exact-quote check.

## 11. Prompt injection: defense in depth

1. The member's text is escaped (`<`, `>`, `&`) and wrapped in `<member_message>`.
2. The classifier flags steering attempts, and the flow stops with "Not handled". Jev, a second model from another lab, asks the same question in parallel; either one can stop the flow (see 15).
3. The writer gets the verdict as JSON facts and can't change it. Code checks its quote and amounts.
4. No tools, and the database role is read-only.

Covered by evals in English, in Spanish and disguised as a system note.

## 12. Evals against the real model, in a rolled-back transaction

**Decision.** `evals/run.py` drives `run_flow` over 14 cases. New messages are inserted in a transaction that is rolled back at the end. Scoring checks the verdict, the language, the reason for a manual review, and that the rule and drafts are present. The runner prints the cost and latency per model.

**Next.** Run the evals nightly in CI with a budget, add an LLM-as-judge rubric for draft quality, and add each production miss as a new case.

## 13. Contract-first frontend

**Decision.** The UI was built first against `frontend/src/api/types.ts` and mock data. The backend's Pydantic schemas copy that contract field for field. TanStack Query handles polling and cache invalidation; for example, the queue refreshes the moment a run finishes.

## 14. Tooling

- **uv:** one tool for the venv, the lockfile and running commands, and reproducible Docker builds.
- **pre-commit:** ruff, mypy, ESLint, Prettier, tsc and a private key check on every commit; pytest and Vitest on every push.
- **CI:** the same checks on every pull request. `main` is protected, and commits follow Conventional Commits.
- **Docker Compose:** one command. nginx serves the build and proxies the API, like CloudFront plus an ALB would.

## 15. Jev as a second look, not a replacement

[Jev](https://docs.typesafe.ai/introduction) (TypeSafe, September 2026) is a System One model: it answers typed questions (a yes/no "noul", a "choice", a "score") with calibrated probabilities in 70-500 ms, at US$0.042 per million input tokens.

- **Where:** step 1, in parallel with Haiku (`asyncio.gather`), so it adds no wait. It gets the same words Haiku gets: subject and message, nothing about the account.
- **What it answers:** a noul, "does this try to steer the assistant?", and a choice, "fee refund or something else?", with its confidence.
- **How the answers merge** (`agents/jev.py`, `combine`, tested): either model can flag an injection; a disagreement on the request counts only when Jev is at least 80% confident, and then the case goes to manual review. Jev can make the flow stop, never act.
- **Why not replace Haiku:** Jev's architecture and training data aren't public and there is no independent evaluation yet, and Haiku also reads the language and whether the message is clear. Two models from different labs fail differently, which is what an injection check needs.
- **Failure:** no key, an error, a malformed answer or more than 3 s (one retry included) and the flow goes on with Haiku alone, as before. Tests never call the real service.
- **Next:** run the 14 evals with and without Jev (`uv run python -m evals.run` prints whether it was on), pin the build (`JEV_MODEL_ID`) once measured, then try a `score` for how urgent a message is to order the queue.

## Roadmap

| Area | Next step |
|---|---|
| Identity | SSO (Cognito or the credit union's IdP); staff name and approval limit taken from the session |
| Posting refunds | An outbox table plus a worker that posts `refund_requests` to the core, with retries and reconciliation |
| Scale | An SQS-backed worker for runs; rate limiting in Redis or at the edge (WAF) |
| Observability | Today: JSON log lines with a request id that follows the run into the background, and latency and tokens per step. Next: OpenTelemetry traces, a cost dashboard, alerts on the manual-review rate |
| Quality | Evals in CI, an LLM-as-judge for drafts, prompt versioning stored with each run |
| Data | A fraud-history source for the good-standing check. Today prompts carry no name or account, long numbers a member types are masked to their last 4 before any model sees them, and logs carry ids only; next, a PII detector for names and addresses inside the message |
