"""GET /cases and GET /cases/{id}: the queue and one case with its evidence."""

from db.models import AgentRun, Conversation, Decision, MemberProfile
from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from tools.bank_data import latest_member_message

from api import schemas
from api.deps import AppDb
from api.present import CaseRecord, detail, summary

router = APIRouter()

NOT_FOUND = "This case doesn't exist."


@router.get("/cases", response_model=list[schemas.CaseSummary], response_model_exclude_none=True)
def list_cases(db: AppDb) -> list[schemas.CaseSummary]:
    # shortcut: a few queries per conversation; fine for one credit union's queue, batch them
    # into one query when the queue grows to thousands.
    ids = db.scalars(select(Conversation.id)).all()
    cases = [load_case(db, conversation_id) for conversation_id in ids]
    cases.sort(key=lambda case: case.received, reverse=True)
    return [summary(case) for case in cases]


@router.get("/cases/{id}", response_model=schemas.CaseDetail, response_model_exclude_none=True)
def get_case(id: int, db: AppDb) -> schemas.CaseDetail:
    return detail(load_case(db, id))


def load_case(db: Session, conversation_id: int) -> CaseRecord:
    """Read one conversation, its member's name, latest message, latest run and decision."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(404, NOT_FOUND)
    profile = db.get(MemberProfile, conversation.member_id)
    message = latest_member_message(db, conversation_id)
    run = db.scalars(
        select(AgentRun)
        .where(AgentRun.conversation_id == conversation_id)
        .order_by(AgentRun.started_at.desc())
        .limit(1)
    ).first()
    decision = db.scalars(
        select(Decision).where(Decision.conversation_id == conversation_id)
    ).first()
    return CaseRecord(
        id=conversation.id,
        subject=conversation.subject,
        member_name=profile.display_name if profile else None,
        message=message,
        received=message.sent_at if message else conversation.created_at,
        run=run,
        decision=decision,
    )
