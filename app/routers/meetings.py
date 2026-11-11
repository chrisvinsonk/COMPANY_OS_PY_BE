import logging
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from ..agents.graph import board_graph
from ..auth import get_current_user
from ..database import SessionLocal, get_db
from ..models import (
    AgentContribution,
    ApprovalEvent,
    BoardMeeting,
    BoardResolution,
    DecisionStatus,
    MeetingRunEvent,
    MeetingStatus,
)
from ..schemas import (
    DecisionCreate,
    MeetingCreate,
    MeetingOut,
    MeetingProgressOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/meetings",
    tags=["board meetings"],
    dependencies=[Depends(get_current_user)],
)


def load_meeting(db: Session, meeting_id: int):
    return (
        db.query(BoardMeeting)
        .options(
            joinedload(BoardMeeting.contributions),
            joinedload(BoardMeeting.resolution),
        )
        .filter(BoardMeeting.id == meeting_id)
        .first()
    )


def add_run_event(
    db: Session,
    meeting_id: int,
    attempt: int,
    event_type: str,
    phase: str,
    message: str,
    role: str | None = None,
):
    event = MeetingRunEvent(
        meeting_id=meeting_id,
        attempt=attempt,
        event_type=event_type,
        phase=phase,
        role=role,
        message=message,
    )
    db.add(event)
    db.commit()
    return event


@router.get("", response_model=list[MeetingOut], tags=["board meetings"])
def list_meetings(db: Session = Depends(get_db)):
    return (
        db.query(BoardMeeting)
        .options(
            joinedload(BoardMeeting.contributions),
            joinedload(BoardMeeting.resolution),
        )
        .order_by(BoardMeeting.created_at.desc())
        .limit(50)
        .all()
    )


@router.post("", response_model=MeetingOut, tags=["board meetings"])
def create_meeting(payload: MeetingCreate, db: Session = Depends(get_db)):
    meeting = BoardMeeting(
        title=payload.title,
        agenda=payload.agenda,
        founder_context=payload.founder_context,
    )
    db.add(meeting)
    db.commit()
    db.refresh(meeting)
    return load_meeting(db, meeting.id)


@router.get("/{meeting_id}", response_model=MeetingOut, tags=["board meetings"])
def get_meeting(meeting_id: int, db: Session = Depends(get_db)):
    meeting = load_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    return meeting


@router.get("/{meeting_id}/progress", response_model=MeetingProgressOut)
def get_meeting_progress(
    meeting_id: int,
    after_id: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    meeting = load_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    events = (
        db.query(MeetingRunEvent)
        .filter(
            MeetingRunEvent.meeting_id == meeting_id,
            MeetingRunEvent.id > after_id,
        )
        .order_by(MeetingRunEvent.id.asc())
        .limit(100)
        .all()
    )
    return {"meeting": meeting, "events": events}


async def run_meeting_in_background(meeting_id: int, attempt: int):
    initial_db = SessionLocal()
    try:
        meeting = initial_db.query(BoardMeeting).filter_by(id=meeting_id).first()
        if not meeting or meeting.status != MeetingStatus.running:
            logger.error("Cannot start board run for meeting %s", meeting_id)
            return
        meeting_input = {
            "title": meeting.title,
            "agenda": meeting.agenda,
            "founder_context": meeting.founder_context,
        }
    finally:
        initial_db.close()

    async def report_progress(event: dict):
        event_db = SessionLocal()
        try:
            add_run_event(
                event_db,
                meeting_id=meeting_id,
                attempt=attempt,
                event_type=event["event_type"],
                phase=event["phase"],
                role=event.get("role"),
                message=event["message"],
            )
        finally:
            event_db.close()

    try:
        result = await board_graph.ainvoke(
            meeting_input,
            config={"configurable": {"progress_callback": report_progress}},
        )
        db = SessionLocal()
        try:
            meeting = db.query(BoardMeeting).filter_by(id=meeting_id).first()
            if not meeting:
                raise RuntimeError(f"Meeting {meeting_id} no longer exists.")
            for role in ("CEO", "CFO", "CTO", "CSO"):
                metadata = result.get("provider_metadata", {}).get(role, {})
                db.add(
                    AgentContribution(
                        meeting_id=meeting_id,
                        role=role,
                        phase="assessment",
                        assessment=result.get("assessments", {}).get(role, ""),
                        model_provider=metadata.get("provider", "unknown"),
                        model_name=metadata.get("model", ""),
                    )
                )
                db.add(
                    AgentContribution(
                        meeting_id=meeting_id,
                        role=role,
                        phase="challenge",
                        critique=result.get("critiques", {}).get(role, ""),
                        model_provider=metadata.get("provider", "unknown"),
                        model_name=metadata.get("model", ""),
                    )
                )
            db.add(
                BoardResolution(
                    meeting_id=meeting_id,
                    recommendation=result["recommendation"],
                    rationale=result.get("rationale", ""),
                    dissent_and_open_questions=result.get("dissent", ""),
                    decision_status=DecisionStatus.pending,
                )
            )
            meeting.status = MeetingStatus.completed
            meeting.completed_at = datetime.now(timezone.utc)
            db.commit()
            add_run_event(
                db,
                meeting_id,
                attempt,
                "run_completed",
                "complete",
                "Board deliberation completed successfully.",
            )
        finally:
            db.close()
    except Exception as exc:
        logger.exception("Board deliberation failed for meeting %s", meeting_id)
        failure_db = SessionLocal()
        try:
            meeting = failure_db.query(BoardMeeting).filter_by(id=meeting_id).first()
            if meeting:
                meeting.status = MeetingStatus.failed
                failure_db.add(
                    MeetingRunEvent(
                        meeting_id=meeting_id,
                        attempt=attempt,
                        event_type="run_failed",
                        phase="failed",
                        message=f"Board deliberation failed: {exc}",
                    )
                )
                failure_db.commit()
        finally:
            failure_db.close()


@router.post(
    "/{meeting_id}/run",
    response_model=MeetingOut,
    status_code=202,
    tags=["board meetings"],
)
async def run_meeting(
    meeting_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    updated = (
        db.query(BoardMeeting)
        .filter(
            BoardMeeting.id == meeting_id,
            BoardMeeting.status.in_([MeetingStatus.draft, MeetingStatus.failed]),
        )
        .update(
            {
                BoardMeeting.status: MeetingStatus.running,
                BoardMeeting.completed_at: None,
            },
            synchronize_session=False,
        )
    )
    if not updated:
        meeting = db.query(BoardMeeting).filter_by(id=meeting_id).first()
        if not meeting:
            raise HTTPException(404, "Meeting not found")
        if meeting.status == MeetingStatus.running:
            raise HTTPException(409, "Meeting is already running")
        raise HTTPException(409, "Meeting has already completed")

    previous_attempt = (
        db.query(func.max(MeetingRunEvent.attempt))
        .filter(MeetingRunEvent.meeting_id == meeting_id)
        .scalar()
        or 0
    )
    attempt = previous_attempt + 1
    db.add(
        MeetingRunEvent(
            meeting_id=meeting_id,
            attempt=attempt,
            event_type="run_started",
            phase="setup",
            message=f"Board deliberation started (attempt {attempt}).",
        )
    )
    db.commit()
    background_tasks.add_task(run_meeting_in_background, meeting_id, attempt)
    return load_meeting(db, meeting_id)


@router.post("/{meeting_id}/decision", response_model=MeetingOut, tags=["board meetings"])
def record_decision(
    meeting_id: int,
    payload: DecisionCreate,
    db: Session = Depends(get_db),
):
    meeting = load_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    if not meeting.resolution:
        raise HTTPException(409, "Run the board meeting before recording a decision")
    mapping = {
        "approve": DecisionStatus.approved,
        "reject": DecisionStatus.rejected,
        "revise": DecisionStatus.revision_requested,
        "defer": DecisionStatus.deferred,
    }
    meeting.resolution.decision_status = mapping[payload.action]
    meeting.resolution.founder_notes = payload.comments
    meeting.resolution.decided_at = datetime.now(timezone.utc)
    db.add(
        ApprovalEvent(
            meeting_id=meeting.id,
            action=payload.action,
            actor=payload.actor,
            comments=payload.comments,
        )
    )
    db.commit()
    return load_meeting(db, meeting_id)
