"""Tests for ADR-024: Proxy Visibility - Dispatch State Tracking."""
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.daemon.atomic_write import atomic_write_json
from orchestrator.daemon.dispatch_state import DispatchState


class TestAtomicWrite:
    """Tests for atomic_write_json function."""

    def test_atomic_write_creates_file(self, tmp_path):
        """Test that atomic_write_json creates a new file."""
        file_path = tmp_path / "test.json"
        data = {"key": "value", "number": 42}

        atomic_write_json(file_path, data)

        assert file_path.exists()
        with open(file_path) as f:
            loaded = json.load(f)
        assert loaded == data

    def test_atomic_write_creates_parent_dirs(self, tmp_path):
        """Test that atomic_write_json creates parent directories."""
        file_path = tmp_path / "nested" / "dirs" / "test.json"
        data = {"nested": True}

        atomic_write_json(file_path, data)

        assert file_path.exists()
        assert file_path.parent.exists()

    def test_atomic_write_overwrites_existing(self, tmp_path):
        """Test that atomic_write_json overwrites existing files."""
        file_path = tmp_path / "test.json"

        atomic_write_json(file_path, {"version": 1})
        atomic_write_json(file_path, {"version": 2})

        with open(file_path) as f:
            loaded = json.load(f)
        assert loaded == {"version": 2}

    def test_atomic_write_no_temp_files_on_success(self, tmp_path):
        """Test that no .tmp files remain after successful write."""
        file_path = tmp_path / "test.json"
        atomic_write_json(file_path, {"data": "test"})

        tmp_files = list(tmp_path.glob("*.tmp"))
        assert len(tmp_files) == 0


class TestDispatchState:
    """Tests for DispatchState dataclass."""

    def test_dispatch_state_creation(self):
        """Test creating a DispatchState."""
        state = DispatchState(
            task_id="T-001",
            phase="PHASE-024",
            proxy="HC-Pro",
        )

        assert state.task_id == "T-001"
        assert state.phase == "PHASE-024"
        assert state.proxy == "HC-Pro"
        assert state.status == "in_flight"
        assert state.started_at > 0

    def test_dispatch_state_save_and_load(self, tmp_path):
        """Test saving and loading DispatchState."""
        state_file = tmp_path / "dispatch.json"

        state = DispatchState(
            task_id="T-002",
            phase="PHASE-017",
            proxy="HC-Flash",
            timeout_at=time.time() + 600,
        )
        state.save(str(state_file))

        loaded = DispatchState.load(str(state_file))

        assert loaded is not None
        assert loaded.task_id == "T-002"
        assert loaded.phase == "PHASE-017"
        assert loaded.proxy == "HC-Flash"
        assert loaded.status == "in_flight"

    def test_dispatch_state_clear(self, tmp_path):
        """Test clearing DispatchState."""
        state_file = tmp_path / "dispatch.json"

        state = DispatchState(task_id="T-003", phase="PHASE-016", proxy="HC-Pro")
        state.save(str(state_file))

        DispatchState.clear(str(state_file))

        loaded = DispatchState.load(str(state_file))
        assert loaded is None

    def test_dispatch_state_load_nonexistent(self, tmp_path):
        """Test loading from nonexistent file returns None."""
        state_file = tmp_path / "nonexistent.json"
        loaded = DispatchState.load(str(state_file))
        assert loaded is None

    def test_dispatch_state_load_invalid_json(self, tmp_path):
        """Test loading from invalid JSON returns None."""
        state_file = tmp_path / "invalid.json"
        state_file.write_text("not valid json")

        loaded = DispatchState.load(str(state_file))
        assert loaded is None


class TestTimeoutEscalation:
    """Tests for timeout escalation thresholds (ADR-024)."""

    def test_timeout_warning_threshold(self, tmp_path):
        """Test that warning is triggered at 5 minute threshold."""
        from orchestrator.daemon.service import (
            DaemonService,
            TIMEOUT_WARNING_THRESHOLD,
        )

        service = DaemonService(
            pid_file=str(tmp_path / "daemon.pid"),
            state_file=str(tmp_path / "daemon-state.json"),
            northstar_path=str(tmp_path / "NORTHSTAR.md"),
        )

        now = time.time()
        dispatch_state = DispatchState(
            task_id="T-007",
            phase="PHASE-024",
            proxy="HC-Pro",
            started_at=now - TIMEOUT_WARNING_THRESHOLD - 10,
        )

        service._check_timeout_escalation(dispatch_state, now)

        assert service.state.get("escalation_T-007", 0) >= 1

    def test_timeout_escalation_reaches_level_3(self, tmp_path):
        """Test that escalation reaches level 3 at 15 minute threshold."""
        from orchestrator.daemon.service import (
            DaemonService,
            TIMEOUT_MARK_THRESHOLD,
        )

        service = DaemonService(
            pid_file=str(tmp_path / "daemon.pid"),
            state_file=str(tmp_path / "daemon-state.json"),
            northstar_path=str(tmp_path / "NORTHSTAR.md"),
        )

        now = time.time()
        dispatch_state = DispatchState(
            task_id="T-008",
            phase="PHASE-024",
            proxy="HC-Pro",
            started_at=now - TIMEOUT_MARK_THRESHOLD - 10,
        )

        with patch.object(service, "_write_timeout_escalation"):
            service._check_timeout_escalation(dispatch_state, now)

        assert service.state.get("escalation_T-008", 0) == 3
        assert service.state.get("timeout_status") == "timed_out"
