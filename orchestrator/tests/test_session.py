"""Tests for session management."""

import json
import pytest
from pathlib import Path

from orchestrator.session import (
    SessionManager,
    SessionContext,
    generate_request_id,
    get_session_manager,
    reset_session_manager,
)


class TestGenerateRequestId:
    def test_format(self):
        rid = generate_request_id()
        assert rid.startswith("req_")
        assert len(rid) == 16  # req_ + 12 hex chars

    def test_unique(self):
        ids = [generate_request_id() for _ in range(100)]
        assert len(set(ids)) == 100


class TestSessionManager:
    @pytest.fixture
    def tmp_project(self, tmp_path):
        (tmp_path / ".claude").mkdir()
        return tmp_path

    def test_get_context_no_state(self, tmp_project):
        mgr = SessionManager(tmp_project)
        ctx = mgr.get_context()
        assert ctx.execution_id is None
        assert ctx.task_id is None

    def test_get_context_with_state(self, tmp_project):
        state_file = tmp_project / ".claude" / "daemon-state.json"
        state_file.write_text(json.dumps({
            "current_task": "exec_123",
            "current_activation": "T-001",
        }))

        mgr = SessionManager(tmp_project)
        ctx = mgr.get_context()
        assert ctx.execution_id == "exec_123"
        assert ctx.task_id == "T-001"

    def test_get_context_with_request(self, tmp_project):
        mgr = SessionManager(tmp_project)
        ctx = mgr.get_context_with_request()
        assert ctx.request_id is not None
        assert ctx.request_id.startswith("req_")

    def test_is_daemon_running_no_heartbeat(self, tmp_project):
        mgr = SessionManager(tmp_project)
        assert not mgr.is_daemon_running()

    def test_is_daemon_running_fresh_heartbeat(self, tmp_project):
        import time
        hb_file = tmp_project / ".claude" / "daemon-heartbeat.json"
        hb_file.write_text(json.dumps({"last_heartbeat": time.time()}))

        mgr = SessionManager(tmp_project)
        assert mgr.is_daemon_running()


class TestSingleton:
    def test_get_session_manager(self):
        reset_session_manager()
        mgr1 = get_session_manager()
        mgr2 = get_session_manager()
        assert mgr1 is mgr2
        reset_session_manager()
