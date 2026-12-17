# Evals

14 member messages run through the real agent flow and the real model. Seven are the seeded conversations. The other seven are new messages from the same members, so the money rules check against real transactions: Ana writing in Spanish, two injection attempts, a question that isn't about a fee, a fee outside the 7-day window and Priya writing in Spanish.

```bash
uv run python -m evals.run
```

A case passes when:
- the verdict is right (refund, exception, decline, manual or not_refund),
- the language is right,
- a manual review gives the expected reason (an injection must be caught *as* an injection),
- and a reply verdict comes with the quoted rule and both drafts.

New messages are inserted in a transaction that is rolled back, so the database is left as it was. The script exits 1 if any case fails. The cases are in [`cases.py`](cases.py), and the scoring is tested in `tests/evals/test_evals.py`.

## Feedback loop: Luis's corrections become cases

Every draft Luis edits, or sends without the refund the agent suggested, joins the suite on the next run (`evals/feedback.py`). Nothing is copied: the cases are read from `app.decisions` when the evals start, and keep only the conversation and the verdict his call implies.

- He refused a refund the rules suggested: the case expects `decline`. It stays red until someone looks at the rule.
- He edited the reply, or rejected an exception or a decline: the case expects the same verdict, so it can't drift.

## Model per step: what it saves

Same 14 cases, run twice on December 17, 2026, with prices from the Anthropic API list:

| Classifier | Writer | Pass rate | Cost for 14 cases | Classify latency (avg) |
|---|---|---|---|---|
| **Haiku 5.5** (what we ship) | Sonnet 5.5 | 14/14 | **US$0.0514** | 1.2 s |
| Sonnet 5.5 | Sonnet 5.5 | 14/14 | US$0.0874 | slower (the step's tokens cost 20× more) |

Haiku classifies just as well here. The run costs **41% less**, and the classify step alone costs about 16 times less: US$0.0024 against about US$0.038. Sonnet stays on the writing step, because that's where tone and quoting the exact rule matter.

To reproduce the comparison:

```bash
ANTHROPIC_CLASSIFIER_MODEL_ID=claude-sonnet-5-5 uv run python -m evals.run
```
