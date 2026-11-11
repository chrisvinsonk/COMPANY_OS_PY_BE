import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents.graph import board_graph
from app.database import Base
from app.models import BoardMeeting, MeetingRunEvent, MeetingStatus
from app.routers import meetings
from app.schemas import MeetingProgressOut


class FakeBoardGraph:
    async def ainvoke(self, _meeting_input, config):
        report = config["configurable"]["progress_callback"]
        await report({
            "event_type": "agent_started",
            "phase": "assessment",
            "role": "CEO",
            "message": "CEO started an independent assessment.",
        })
        await report({
            "event_type": "agent_completed",
            "phase": "assessment",
            "role": "CEO",
            "message": "CEO completed its independent assessment.",
        })
        return {
            "assessments": {role: f"{role} assessment" for role in ("CEO", "CFO", "CTO", "CSO")},
            "critiques": {role: f"{role} challenge" for role in ("CEO", "CFO", "CTO", "CSO")},
            "recommendation": "Board recommendation",
            "provider_metadata": {},
        }


class FailingBoardGraph:
    async def ainvoke(self, _meeting_input, config):
        raise RuntimeError("Local model is unavailable")


class MeetingProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "progress-tests.db"
        self.engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        self.db = self.session_factory()
        meeting = BoardMeeting(
            title="Progress test",
            agenda="Test persistent progress events and status.",
        )
        self.db.add(meeting)
        self.db.commit()
        self.meeting_id = meeting.id
        self.session_local_patch = patch(
            "app.routers.meetings.SessionLocal",
            self.session_factory,
        )
        self.session_local_patch.start()

    def tearDown(self):
        self.session_local_patch.stop()
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def start_run(self, graph):
        tasks = BackgroundTasks()
        with patch("app.routers.meetings.board_graph", graph):
            meeting = asyncio.run(meetings.run_meeting(self.meeting_id, tasks, self.db))
            self.assertEqual(meeting.status, MeetingStatus.running)
            asyncio.run(tasks())
        self.db.expire_all()

    def test_run_executes_in_background_and_persists_agent_events(self):
        self.start_run(FakeBoardGraph())

        meeting = self.db.query(BoardMeeting).filter_by(id=self.meeting_id).one()
        self.assertEqual(meeting.status, MeetingStatus.completed)
        self.assertEqual(len(meeting.contributions), 8)

        progress = meetings.get_meeting_progress(self.meeting_id, 0, self.db)
        self.assertEqual(progress["meeting"].status, MeetingStatus.completed)
        validated_progress = MeetingProgressOut.model_validate(progress)
        self.assertEqual(validated_progress.meeting.id, self.meeting_id)
        self.assertEqual(
            [event.event_type for event in validated_progress.events],
            ["run_started", "agent_started", "agent_completed", "run_completed"],
        )

        last_event_id = validated_progress.events[-1].id
        later_progress = meetings.get_meeting_progress(
            self.meeting_id,
            last_event_id,
            self.db,
        )
        self.assertEqual(later_progress["events"], [])

    def test_failed_run_is_logged_and_can_be_retried(self):
        self.start_run(FailingBoardGraph())
        meeting = self.db.query(BoardMeeting).filter_by(id=self.meeting_id).one()
        self.assertEqual(meeting.status, MeetingStatus.failed)

        self.start_run(FakeBoardGraph())
        meeting = self.db.query(BoardMeeting).filter_by(id=self.meeting_id).one()
        self.assertEqual(meeting.status, MeetingStatus.completed)
        attempts = (
            self.db.query(MeetingRunEvent.attempt)
            .filter(MeetingRunEvent.meeting_id == self.meeting_id)
            .distinct()
            .order_by(MeetingRunEvent.attempt)
            .all()
        )
        self.assertEqual([attempt[0] for attempt in attempts], [1, 2])

    def test_running_meeting_cannot_be_started_twice(self):
        tasks = BackgroundTasks()
        with patch("app.routers.meetings.board_graph", FakeBoardGraph()):
            asyncio.run(meetings.run_meeting(self.meeting_id, tasks, self.db))
            with self.assertRaises(HTTPException) as error:
                asyncio.run(meetings.run_meeting(self.meeting_id, BackgroundTasks(), self.db))
        self.assertEqual(error.exception.status_code, 409)

    def test_graph_emits_agent_and_phase_progress(self):
        progress_events = []

        async def record_progress(event):
            progress_events.append(event)

        with patch(
            "app.agents.graph.call_role",
            new=AsyncMock(return_value=("agent response", "local", "test-model")),
        ):
            asyncio.run(
                board_graph.ainvoke(
                    {
                        "title": "Progress test",
                        "agenda": "Test graph progress callbacks.",
                        "founder_context": "",
                    },
                    config={"configurable": {"progress_callback": record_progress}},
                )
            )

        agent_events = [event for event in progress_events if event["event_type"] == "agent_started"]
        self.assertEqual(len(agent_events), 9)
        self.assertEqual(
            {event["phase"] for event in progress_events if event["event_type"] == "phase_started"},
            {"assessment", "challenge", "synthesis"},
        )


if __name__ == "__main__":
    unittest.main()
