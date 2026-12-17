"""GET /cases and GET /cases/{id}: the queue and one case with its evidence."""

import logging
import uuid

from agents.flow import CRASHED, end_run, execute_run, start_run
from agents.llm import StructuredAgent
from db.models import AgentRun, AuditEvent, Conversation, Decision, MemberProfile
from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from tools.bank_data import latest_member_message

from api import schemas
from api.deps import Agents, AppDb, CaseId, app_db, open_session, read_db
from api.observability import request_id as current_request
from api.present import STAFF, CaseRecord, detail, summary

router = APIRouter()
log = logging.getLogger(__name__)

NOT_FOUND = "This case doesn't exist."
ALREADY_DECIDED = "This case is already decided."


@router.get("/cases", response_model=list[schemas.CaseSummary], response_model_exclude_none=True)
def list_cases(db: AppDb) -> list[schemas.CaseSummary]:
    # shortcut: a few queries per conversation; fine for one credit union's queue, batch them
    # into one query when the queue grows to thousands.
    # Closed in the core means nothing is left for Luis to do there.
    ids = db.scalars(select(Conversation.id).where(Conversation.status != "closed")).all()
    cases = [load_case(db, conversation_id) for conversation_id in ids]
    cases.sort(key=lambda case: case.received, reverse=True)
    return [summary(case) for case in cases]


@router.get("/cases/{id}", response_model=schemas.CaseDetail, response_model_exclude_none=True)
def get_case(id: CaseId, db: AppDb) -> schemas.CaseDetail:
    return detail(load_case(db, id))


@router.post(
    "/cases/{id}/run",
    status_code=202,
    response_model=schemas.CaseDetail,
    response_model_exclude_none=True,
)
def run_case(
    id: CaseId, db: AppDb, agents: Agents, request: Request, background: BackgroundTasks
) -> schemas.CaseDetail:
    """Start the agent and answer at once; the screen polls GET /cases/{id} while it runs."""
    if load_case(db, id).decision is not None:
        raise HTTPException(409, ALREADY_DECIDED)
    run, created = start_run(db, id)
    if created:
        db.add(AuditEvent(actor=STAFF, action="run_started", conversation_id=id, details={}))
        db.commit()
        rid = current_request.get()  # the run's log lines carry the id of the click that started it
        background.add_task(_run_in_background, request.app, run.id, *agents, request_id=rid)
    return detail(load_case(db, id))


async def _run_in_background(
    app: FastAPI,
    run_id: uuid.UUID,
    classifier: StructuredAgent | None,
    writer: StructuredAgent | None,
    request_id: str = "-",
) -> None:
    """The flow, with its own sessions: the request's are closed by now.

    The flow only gets the read-only session; the app's session saves the run and the audit.
    """
    current_request.set(request_id)
    try:
        await _execute(app, run_id, classifier, writer)
    except Exception as error:  # e.g. no free connection: end the run instead of leaving it
        log.exception("Background run failed to execute: %s", type(error).__name__)
        try:
            with open_session(app, app_db) as db:
                run = db.get_one(AgentRun, run_id)
                if run.status == "running":
                    end_run(run, CRASHED)
                    db.commit()
        except Exception:
            log.exception("Couldn't mark run %s as failed; it ends as stalled", run_id)


async def _execute(
    app: FastAPI,
    run_id: uuid.UUID,
    classifier: StructuredAgent | None,
    writer: StructuredAgent | None,
) -> None:
    with open_session(app, read_db) as read, open_session(app, app_db) as db:
        run = await execute_run(read, db, db.get_one(AgentRun, run_id), classifier, writer)
        details = {"status": run.status, "verdict": run.verdict}
        db.add(
            AuditEvent(
                actor="agent",
                action="run_finished",
                conversation_id=run.conversation_id,
                details=details,
            )
        )
        db.commit()


def load_case(db: Session, conversation_id: int) -> CaseRecord:
    """One conversation: member name, latest message and run, decision and audit trail."""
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
    history = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.conversation_id == conversation_id)
        .order_by(AuditEvent.at, AuditEvent.id)
    ).all()
    return CaseRecord(
        id=conversation.id,
        subject=conversation.subject,
        member_name=profile.display_name if profile else None,
        message=message,
        received=message.sent_at if message else conversation.created_at,
        run=run,
        decision=decision,
        history=list(history),
    )
