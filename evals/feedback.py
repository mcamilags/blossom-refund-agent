"""Luis's corrections as evals: every draft he edits or rejects joins the suite on the next run.

The decisions table is already the record of what he did, so nothing is copied: this reads it
when the evals start. A case keeps only the conversation id and the verdict he implied; the
member's message is read again from the database, and his reply text never leaves it.
"""

from typing import cast, get_args

from db.models import AgentRun, Decision
from sqlalchemy import select
from sqlalchemy.orm import Session

from evals.cases import EvalCase, Verdict


def expected_verdict(action: str, suggested: str | None) -> Verdict | None:
    """What Luis's call says the verdict should have been. None when it says nothing."""
    if suggested not in get_args(Verdict):
        return None
    if action == "reject" and suggested == "refund":
        return "decline"  # he refused a refund the rules suggested: a rule to look at
    # An edit kept the money decision and changed the words; a rejected exception or decline
    # agrees with the suggestion. Either way the verdict must not drift.
    return cast(Verdict, suggested)


def feedback_cases(session: Session) -> list[EvalCase]:
    rows = session.execute(
        select(Decision.conversation_id, Decision.action, AgentRun.result)
        .join(AgentRun, Decision.run_id == AgentRun.id)
        .where(Decision.action.in_(("edit", "reject")))
        .order_by(Decision.created_at)
    )
    cases = []
    for conversation_id, action, result in rows:
        verdict = expected_verdict(action, (result or {}).get("verdict"))
        if verdict is None:
            continue
        done = "edited the reply" if action == "edit" else "sent it without a refund"
        cases.append(
            EvalCase(
                name=f"feedback: Luis {done} on conversation {conversation_id}",
                verdict=verdict,
                language=(result or {}).get("language", "en"),
                conversation_id=conversation_id,
            )
        )
    return cases
