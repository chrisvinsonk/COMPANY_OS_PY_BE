from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload
from ..auth import get_current_user
from ..database import get_db
from ..models import BoardMeeting, AgentContribution, BoardResolution, ApprovalEvent, MeetingStatus, DecisionStatus
from ..schemas import MeetingCreate, MeetingOut, DecisionCreate
from ..agents.graph import board_graph

router = APIRouter(
    prefix="/api/meetings",
    tags=["board meetings"],
    dependencies=[Depends(get_current_user)],
)

def load_meeting(db: Session, meeting_id: int):
    return (db.query(BoardMeeting)
            .options(joinedload(BoardMeeting.contributions), joinedload(BoardMeeting.resolution))
            .filter(BoardMeeting.id == meeting_id).first())

@router.get("", response_model=list[MeetingOut], tags=["board meetings"])
def list_meetings(db: Session = Depends(get_db)):
    return (db.query(BoardMeeting)
            .options(joinedload(BoardMeeting.contributions), joinedload(BoardMeeting.resolution))
            .order_by(BoardMeeting.created_at.desc()).limit(50).all())

@router.post("", response_model=MeetingOut, tags=["board meetings"])
def create_meeting(payload: MeetingCreate, db: Session = Depends(get_db)):
    meeting = BoardMeeting(title=payload.title, agenda=payload.agenda, founder_context=payload.founder_context)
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

@router.post("/{meeting_id}/run", response_model=MeetingOut, tags=["board meetings"])
async def run_meeting(meeting_id: int, db: Session = Depends(get_db)):
    meeting = load_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    if meeting.status == MeetingStatus.running:
        raise HTTPException(409, "Meeting is already running")
    meeting.status = MeetingStatus.running
    db.commit()
    try:
        result = await board_graph.ainvoke({
            "title": meeting.title, "agenda": meeting.agenda, "founder_context": meeting.founder_context
        })
        for role in ("CEO", "CFO", "CTO", "CSO"):
            meta = result.get("provider_metadata", {}).get(role, {})
            db.add(AgentContribution(
                meeting_id=meeting.id, role=role, phase="assessment",
                assessment=result.get("assessments", {}).get(role, ""),
                model_provider=meta.get("provider", "unknown"), model_name=meta.get("model", "")
            ))
            db.add(AgentContribution(
                meeting_id=meeting.id, role=role, phase="challenge",
                critique=result.get("critiques", {}).get(role, ""),
                model_provider=meta.get("provider", "unknown"), model_name=meta.get("model", "")
            ))
        db.add(BoardResolution(
            meeting_id=meeting.id, recommendation=result["recommendation"],
            rationale=result.get("rationale", ""), dissent_and_open_questions=result.get("dissent", ""),
            decision_status=DecisionStatus.pending
        ))
        meeting.status = MeetingStatus.completed
        meeting.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        db.rollback()
        meeting = db.query(BoardMeeting).filter_by(id=meeting_id).first()
        meeting.status = MeetingStatus.failed
        db.commit()
        raise HTTPException(502, f"Board deliberation failed: {str(exc)}")
    return load_meeting(db, meeting_id)

@router.post("/{meeting_id}/decision", response_model=MeetingOut, tags=["board meetings"])
def record_decision(meeting_id: int, payload: DecisionCreate, db: Session = Depends(get_db)):
    meeting = load_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    if not meeting.resolution:
        raise HTTPException(409, "Run the board meeting before recording a decision")
    mapping = {
        "approve": DecisionStatus.approved, "reject": DecisionStatus.rejected,
        "revise": DecisionStatus.revision_requested, "defer": DecisionStatus.deferred,
    }
    meeting.resolution.decision_status = mapping[payload.action]
    meeting.resolution.founder_notes = payload.comments
    meeting.resolution.decided_at = datetime.now(timezone.utc)
    db.add(ApprovalEvent(meeting_id=meeting.id, action=payload.action, actor=payload.actor, comments=payload.comments))
    db.commit()
    return load_meeting(db, meeting_id)
