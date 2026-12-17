"""POST /cases/{id}/decision: Luis approves, edits or rejects. The one action that moves money.

Idempotent: the same Idempotency-Key twice returns the first decision, and the refund exists
once. The decision, the refund request and the audit event are saved in one transaction.
The amount and the fee come from the evidence of the run Luis saw, never from the request.
"""

from decimal import Decimal
from typing import Annotated, Any

from db.models import AuditEvent, Decision, RefundRequest
from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api import schemas
from api.cases import ALREADY_DECIDED, load_case
from api.deps import AppDb, CaseId
from api.present import STAFF, CaseRecord, detail

router = APIRouter()

KEYS_DIFFER = "The request's two idempotency keys don't match."
KEY_REUSED = "This request was already used for another case."
KEY_CHANGED = "This request was already sent with different details."
STILL_RUNNING = "The check is still running. Wait for it to finish."
NO_FEE = "There's no fee to refund in this case. Send a reply without a refund."
NOT_ELIGIBLE = "This fee doesn't qualify for a refund. Send a reply without a refund."
SUPERVISOR = "This refund is over your limit and needs a supervisor."
FEE_REFUNDED = "This fee has already been refunded."

REFUNDABLE = ("refund", "exception")


@router.post(
    "/cases/{id}/decision",
    response_model=schemas.CaseDetail,
    response_model_exclude_none=True,
)
def decide(
    id: CaseId,
    body: schemas.DecisionInput,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=64)],
    db: AppDb,
) -> schemas.CaseDetail:
    if idempotency_key != body.idempotency_key:
        raise HTTPException(422, KEYS_DIFFER)
    case = load_case(db, id)

    same = _by_key(db, idempotency_key)
    if same is not None:  # a repeat: answer with the first decision, change nothing
        _check_repeat(same, id, body)
        return detail(case)
    if case.decision is not None:
        raise HTTPException(409, ALREADY_DECIDED)

    refund = _refund_to_make(case, body.action)
    result = case.run.result or {} if case.run else {}
    try:  # all three rows, or none; a unique index can refuse at the flush or the commit
        decision = Decision(
            conversation_id=id,
            run_id=case.run.id if case.run else None,
            idempotency_key=idempotency_key,
            action=body.action,
            reply=body.reply,
            decided_by=STAFF,
        )
        db.add(decision)
        db.flush()  # decision.id for the refund request
        if refund:
            db.add(RefundRequest(decision_id=decision.id, **refund))
        db.add(
            AuditEvent(
                actor=STAFF,
                action="decided",
                conversation_id=id,
                details={
                    "action": body.action,
                    "refund_amount": str(refund["amount"]) if refund else None,
                    "verdict": result.get("verdict"),
                    "reason": result.get("reason"),
                },
            )
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        return _lost_race(db, id, body, error)
    return detail(load_case(db, id))


def _by_key(db: Session, key: str) -> Decision | None:
    return db.scalars(select(Decision).where(Decision.idempotency_key == key)).first()


def _refund_to_make(case: CaseRecord, action: str) -> dict[str, Any] | None:
    """What to refund, from the run's evidence. Refuses a refund the evidence doesn't support."""
    if case.run is not None and case.run.status == "running":
        raise HTTPException(409, STILL_RUNNING)
    if action == "reject":
        return None
    result = case.run.result if case.run and case.run.status == "done" else None
    fee = (result or {}).get("fee")
    if not result or not fee:
        raise HTTPException(409, NO_FEE)
    if result["verdict"] not in REFUNDABLE:
        raise HTTPException(409, NOT_ELIGIBLE)
    if result["needs_supervisor"]:
        raise HTTPException(409, SUPERVISOR)
    return {
        "sub_account_id": fee["sub_account_id"],
        "fee_transaction_id": fee["id"],
        "amount": -Decimal(fee["amount"]),  # the fee is money out; the refund puts it back
    }


def _check_repeat(same: Decision, id: int, body: schemas.DecisionInput) -> None:
    """A retry repeats the request exactly. Anything else under the same key is refused."""
    if same.conversation_id != id:
        raise HTTPException(409, KEY_REUSED)
    if (same.action, same.reply) != (body.action, body.reply):
        raise HTTPException(409, KEY_CHANGED)


def _lost_race(
    db: Session, id: int, body: schemas.DecisionInput, error: IntegrityError
) -> schemas.CaseDetail:
    """Another request saved first (same click twice, two tabs). Answer like a repeat would."""
    same = _by_key(db, body.idempotency_key)
    if same is not None:
        _check_repeat(same, id, body)
        return detail(load_case(db, id))
    if "fee_transaction_id" in str(error.orig):
        raise HTTPException(409, FEE_REFUNDED) from error
    raise HTTPException(409, ALREADY_DECIDED) from error
