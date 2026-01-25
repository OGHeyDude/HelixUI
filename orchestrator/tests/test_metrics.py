"""Tests for observability metrics module."""

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from orchestrator.observability.metrics import (
    TaskMetrics,
    MetricsSummary,
    MetricsCollector,
    LatencyStats,
    _serialize_datetime,
    _deserialize_datetime,
)


class TestTaskMetrics:
    """Tests for TaskMetrics dataclass."""

    def test_total_duration_with_end_time(self):
        """total_duration computes correctly when task is complete."""
        start = datetime(2026, 1, 15, 10, 0, 0)
        end = datetime(2026, 1, 15, 10, 5, 30)

        metrics = TaskMetrics(
            task_id="TASK-001",
            start_time=start,
            end_time=end,
        )

        assert metrics.total_duration == 330.0  # 5 min 30 sec

    def test_total_duration_without_end_time(self):
        """total_duration returns elapsed time when task in progress."""
        start = datetime.now() - timedelta(seconds=60)

        metrics = TaskMetrics(
            task_id="TASK-001",
            start_time=start,
        )

        # Should be approximately 60 seconds
        assert 59 < metrics.total_duration < 62

    def test_to_dict_serialization(self):
        """to_dict produces JSON-serializable output."""
        metrics = TaskMetrics(
            task_id="TASK-001",
            start_time=datetime(2026, 1, 15, 10, 0, 0),
            end_time=datetime(2026, 1, 15, 10, 5, 0),
            stage_durations={"worktree": 4.2, "tdd_red": 22.1},
            green_retries=3,
            model_calls={"flash": 5, "pro": 1},
            final_status="complete",
        )

        result = metrics.to_dict()

        assert result["task_id"] == "TASK-001"
        assert result["stage_durations"] == {"worktree": 4.2, "tdd_red": 22.1}
        assert result["green_retries"] == 3
        assert result["model_calls"] == {"flash": 5, "pro": 1}
        assert result["final_status"] == "complete"
        assert result["total_duration"] == 300.0
        # Verify JSON serializable
        json.dumps(result)

    def test_from_dict_deserialization(self):
        """from_dict reconstructs TaskMetrics correctly."""
        data = {
            "task_id": "TASK-002",
            "start_time": "2026-01-15T10:00:00.000000Z",
            "end_time": "2026-01-15T10:10:00.000000Z",
            "stage_durations": {"qa": 15.5},
            "green_retries": 2,
            "model_calls": {"opus": 1},
            "final_status": "blocked",
            "blocked_stage": "qa",
            "blocked_reason": "Code quality issues",
        }

        metrics = TaskMetrics.from_dict(data)

        assert metrics.task_id == "TASK-002"
        assert metrics.green_retries == 2
        assert metrics.final_status == "blocked"
        assert metrics.blocked_stage == "qa"
        assert metrics.blocked_reason == "Code quality issues"

    def test_roundtrip_serialization(self):
        """to_dict -> from_dict preserves data."""
        original = TaskMetrics(
            task_id="TASK-003",
            start_time=datetime(2026, 1, 15, 12, 0, 0),
            end_time=datetime(2026, 1, 15, 12, 30, 0),
            stage_durations={"worktree": 1.0, "tdd_red": 10.0, "tdd_green": 50.0},
            green_retries=5,
            model_calls={"flash": 10, "pro": 2},
            final_status="complete",
        )

        restored = TaskMetrics.from_dict(original.to_dict())

        assert restored.task_id == original.task_id
        assert restored.stage_durations == original.stage_durations
        assert restored.green_retries == original.green_retries
        assert restored.model_calls == original.model_calls
        assert restored.final_status == original.final_status


class TestMetricsSummary:
    """Tests for MetricsSummary dataclass."""

    def test_to_dict_rounds_floats(self):
        """to_dict rounds floating point values for readability."""
        summary = MetricsSummary(
            total_tasks=10,
            completed_tasks=8,
            blocked_tasks=2,
            avg_task_duration=123.456789,
            avg_stage_durations={"worktree": 1.111111, "tdd": 99.999999},
            total_retries=15,
            model_call_counts={"flash": 50, "pro": 10},
        )

        result = summary.to_dict()

        assert result["avg_task_duration"] == 123.46
        assert result["avg_stage_durations"]["worktree"] == 1.11
        assert result["avg_stage_durations"]["tdd"] == 100.0


class TestMetricsCollector:
    """Tests for MetricsCollector."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    @pytest.fixture
    def collector(self, temp_metrics_file):
        """Create a MetricsCollector with temporary file."""
        return MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)

    def test_start_and_end_task(self, collector):
        """Basic task start/end workflow."""
        collector.start_task("TASK-001")

        assert "TASK-001" in collector._current_tasks
        current = collector.get_current_task()
        assert current is not None
        assert current.task_id == "TASK-001"

        collector.end_task("TASK-001", "complete")

        assert "TASK-001" not in collector._current_tasks
        assert len(collector._completed) == 1
        assert collector._completed[0].final_status == "complete"

    def test_stage_timing(self, collector):
        """Stage start/end records duration."""
        collector.start_task("TASK-001")
        collector.start_stage("TASK-001", "worktree")

        time.sleep(0.1)  # 100ms

        collector.end_stage("TASK-001", "worktree")

        metrics = collector.get_current_task()
        assert "worktree" in metrics.stage_durations
        assert metrics.stage_durations["worktree"] >= 0.1

    def test_retry_recording(self, collector):
        """record_retry increments green_retries counter."""
        collector.start_task("TASK-001")
        collector.record_retry("TASK-001", "tdd_green")
        collector.record_retry("TASK-001", "tdd_green")
        collector.record_retry("TASK-001", "tdd_green")

        metrics = collector.get_current_task()
        assert metrics.green_retries == 3

    def test_model_call_recording(self, collector):
        """record_model_call tracks calls per model."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash")
        collector.record_model_call("TASK-001", "flash")
        collector.record_model_call("TASK-001", "pro")

        metrics = collector.get_current_task()
        assert metrics.model_calls == {"flash": 2, "pro": 1}

    def test_blocked_task(self, collector):
        """end_task records blocked stage and reason."""
        collector.start_task("TASK-001")
        collector.end_task(
            "TASK-001",
            "blocked",
            blocked_stage="qa",
            blocked_reason="Code quality insufficient",
        )

        metrics = collector._completed[0]
        assert metrics.final_status == "blocked"
        assert metrics.blocked_stage == "qa"
        assert metrics.blocked_reason == "Code quality insufficient"

    def test_get_summary_empty(self, collector):
        """get_summary returns zeroed summary when no tasks."""
        summary = collector.get_summary()

        assert summary.total_tasks == 0
        assert summary.completed_tasks == 0
        assert summary.avg_task_duration == 0.0
        assert summary.avg_stage_durations == {}

    def test_get_summary_with_data(self, collector):
        """get_summary computes correct aggregates."""
        # Complete two tasks
        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {"worktree": 2.0}
        collector._current_tasks["TASK-001"].green_retries = 2
        collector._current_tasks["TASK-001"].model_calls = {"flash": 3}
        collector.end_task("TASK-001", "complete")

        collector.start_task("TASK-002")
        collector._current_tasks["TASK-002"].stage_durations = {"worktree": 4.0}
        collector._current_tasks["TASK-002"].green_retries = 1
        collector._current_tasks["TASK-002"].model_calls = {"flash": 2, "pro": 1}
        collector.end_task("TASK-002", "blocked", blocked_stage="tdd")

        summary = collector.get_summary()

        assert summary.total_tasks == 2
        assert summary.completed_tasks == 1
        assert summary.blocked_tasks == 1
        assert summary.avg_stage_durations["worktree"] == 3.0  # (2+4)/2
        assert summary.total_retries == 3  # 2+1
        assert summary.model_call_counts == {"flash": 5, "pro": 1}

    def test_persistence(self, temp_metrics_file):
        """Metrics persist across collector instances."""
        # First collector - add data
        collector1 = MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)
        collector1.start_task("TASK-001")
        collector1.record_retry("TASK-001", "tdd_green")
        collector1.end_task("TASK-001", "complete")

        # Second collector - load existing
        collector2 = MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)

        assert len(collector2._completed) == 1
        assert collector2._completed[0].task_id == "TASK-001"
        assert collector2._completed[0].green_retries == 1

    def test_corrupt_file_handling(self, temp_metrics_file):
        """Corrupt metrics file handled gracefully."""
        # Write corrupt JSON
        temp_metrics_file.parent.mkdir(parents=True, exist_ok=True)
        temp_metrics_file.write_text("{invalid json")

        # Should not raise, starts fresh
        collector = MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)

        assert len(collector._completed) == 0

    def test_missing_file_handling(self, tmp_path):
        """Missing metrics file handled gracefully."""
        path = tmp_path / "nonexistent" / "metrics.json"

        collector = MetricsCollector(str(path), save_debounce_ms=0)

        assert len(collector._completed) == 0

    def test_export_json(self, collector):
        """export_json produces complete snapshot."""
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")

        export = collector.export_json()

        assert "last_updated" in export
        assert "summary" in export
        assert "completed_tasks" in export
        assert "in_progress_tasks" in export
        assert export["summary"]["total_tasks"] == 1
        # Verify JSON serializable
        json.dumps(export)

    def test_clear_history_all(self, collector):
        """clear_history removes all completed metrics."""
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")
        collector.start_task("TASK-002")
        collector.end_task("TASK-002", "complete")

        count = collector.clear_history()

        assert count == 2
        assert len(collector._completed) == 0

    def test_clear_history_before_date(self, collector):
        """clear_history with date removes only older entries."""
        # Add task with fixed end time
        collector.start_task("TASK-OLD")
        collector.end_task("TASK-OLD", "complete")
        collector._completed[0].end_time = datetime(2026, 1, 1)

        collector.start_task("TASK-NEW")
        collector.end_task("TASK-NEW", "complete")
        collector._completed[1].end_time = datetime(2026, 1, 15)

        # Clear entries before Jan 10
        count = collector.clear_history(before=datetime(2026, 1, 10))

        assert count == 1
        assert len(collector._completed) == 1
        assert collector._completed[0].task_id == "TASK-NEW"

    def test_get_task_metrics_current(self, collector):
        """get_task_metrics finds current task."""
        collector.start_task("TASK-001")

        metrics = collector.get_task_metrics("TASK-001")

        assert metrics is not None
        assert metrics.task_id == "TASK-001"

    def test_get_task_metrics_completed(self, collector):
        """get_task_metrics finds completed task."""
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")

        metrics = collector.get_task_metrics("TASK-001")

        assert metrics is not None
        assert metrics.final_status == "complete"

    def test_get_task_metrics_not_found(self, collector):
        """get_task_metrics returns None for unknown task."""
        metrics = collector.get_task_metrics("NONEXISTENT")

        assert metrics is None

    def test_get_completed_tasks_empty(self, collector):
        """get_completed_tasks returns empty list when no completed tasks."""
        tasks = collector.get_completed_tasks()

        assert tasks == []

    def test_get_completed_tasks_returns_copy(self, collector):
        """get_completed_tasks returns a copy, not the internal list."""
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")

        tasks = collector.get_completed_tasks()
        tasks.clear()  # Modify returned list

        # Internal list should be unaffected
        assert len(collector.get_completed_tasks()) == 1

    def test_get_completed_tasks_all_completed(self, collector):
        """get_completed_tasks returns all completed tasks."""
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")
        collector.start_task("TASK-002")
        collector.end_task("TASK-002", "blocked")

        tasks = collector.get_completed_tasks()

        assert len(tasks) == 2
        assert tasks[0].task_id == "TASK-001"
        assert tasks[1].task_id == "TASK-002"

    def test_stage_end_without_start_warning(self, collector, caplog):
        """end_stage without start_stage logs warning."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.WARNING)

        try:
            collector.start_task("TASK-001")
            collector.end_stage("TASK-001", "worktree")

            assert "was not started" in caplog.text
        finally:
            parent_logger.propagate = original_propagate

    def test_restart_task_warning(self, collector, caplog):
        """start_task on existing task logs warning and resets."""
        import logging
        # Enable propagation on parent logger so caplog can capture
        parent_logger = logging.getLogger("orchestrator")
        original_propagate = parent_logger.propagate
        parent_logger.propagate = True
        caplog.set_level(logging.WARNING)

        try:
            collector.start_task("TASK-001")
            collector.record_retry("TASK-001", "tdd_green")

            collector.start_task("TASK-001")  # Restart

            assert "already started" in caplog.text
            # Metrics should be reset
            assert collector._current_tasks["TASK-001"].green_retries == 0
        finally:
            parent_logger.propagate = original_propagate


class TestDatetimeSerialization:
    """Tests for datetime serialization helpers."""

    def test_serialize_datetime(self):
        """_serialize_datetime produces ISO format."""
        dt = datetime(2026, 1, 15, 14, 30, 45, 123456)
        result = _serialize_datetime(dt)

        assert result == "2026-01-15T14:30:45.123456Z"

    def test_deserialize_datetime(self):
        """_deserialize_datetime parses ISO format."""
        result = _deserialize_datetime("2026-01-15T14:30:45.123456Z")

        assert result.year == 2026
        assert result.month == 1
        assert result.day == 15
        assert result.hour == 14
        assert result.minute == 30
        assert result.microsecond == 123456

    def test_deserialize_without_microseconds(self):
        """_deserialize_datetime handles timestamps without microseconds."""
        result = _deserialize_datetime("2026-01-15T14:30:45Z")

        assert result.year == 2026
        assert result.microsecond == 0


class TestLatencyStats:
    """Tests for LatencyStats dataclass."""

    def test_latency_stats_creation(self):
        """LatencyStats can be created with all fields."""
        stats = LatencyStats(
            avg_ms=50.5,
            p95_ms=120.0,
            min_ms=10.0,
            max_ms=200.0,
            sample_count=100,
        )
        assert stats.avg_ms == 50.5
        assert stats.p95_ms == 120.0
        assert stats.min_ms == 10.0
        assert stats.max_ms == 200.0
        assert stats.sample_count == 100

    def test_latency_stats_to_dict_rounds_values(self):
        """to_dict rounds floating point values."""
        stats = LatencyStats(
            avg_ms=50.555555,
            p95_ms=120.999999,
            min_ms=10.111111,
            max_ms=200.666666,
            sample_count=100,
        )
        result = stats.to_dict()
        assert result["avg_ms"] == 50.56
        assert result["p95_ms"] == 121.0
        assert result["min_ms"] == 10.11
        assert result["max_ms"] == 200.67
        assert result["sample_count"] == 100


class TestLatencyTracking:
    """Tests for latency tracking in MetricsCollector."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    @pytest.fixture
    def collector(self, temp_metrics_file):
        """Create a MetricsCollector with temporary file."""
        return MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)

    def test_record_model_call_with_latency(self, collector):
        """record_model_call tracks latency when provided."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=45.2)
        collector.record_model_call("TASK-001", "flash", latency_ms=52.8)
        collector.record_model_call("TASK-001", "pro", latency_ms=125.0)

        metrics = collector.get_current_task()
        assert metrics.model_calls == {"flash": 2, "pro": 1}
        assert metrics.model_latencies == {
            "flash": [45.2, 52.8],
            "pro": [125.0],
        }

    def test_record_model_call_without_latency(self, collector):
        """record_model_call works without latency (backward compat)."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash")
        collector.record_model_call("TASK-001", "flash")

        metrics = collector.get_current_task()
        assert metrics.model_calls == {"flash": 2}
        assert metrics.model_latencies == {}  # No latencies tracked

    def test_record_model_call_mixed_latency(self, collector):
        """record_model_call handles mix of calls with/without latency."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=50.0)
        collector.record_model_call("TASK-001", "flash")  # No latency
        collector.record_model_call("TASK-001", "flash", latency_ms=60.0)

        metrics = collector.get_current_task()
        assert metrics.model_calls == {"flash": 3}
        assert metrics.model_latencies == {"flash": [50.0, 60.0]}

    def test_latency_stats_in_summary(self, collector):
        """get_summary includes latency statistics."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=40.0)
        collector.record_model_call("TASK-001", "flash", latency_ms=50.0)
        collector.record_model_call("TASK-001", "flash", latency_ms=60.0)
        collector.record_model_call("TASK-001", "pro", latency_ms=100.0)
        collector.end_task("TASK-001", "complete")

        summary = collector.get_summary()

        assert "flash" in summary.model_latency_stats
        assert "pro" in summary.model_latency_stats

        flash_stats = summary.model_latency_stats["flash"]
        assert flash_stats.avg_ms == 50.0  # (40+50+60)/3
        assert flash_stats.min_ms == 40.0
        assert flash_stats.max_ms == 60.0
        assert flash_stats.sample_count == 3

        pro_stats = summary.model_latency_stats["pro"]
        assert pro_stats.avg_ms == 100.0
        assert pro_stats.sample_count == 1

    def test_latency_stats_p95_calculation(self, collector):
        """P95 latency is calculated correctly."""
        collector.start_task("TASK-001")
        # Add 20 samples: 1, 2, 3, ..., 20
        for i in range(1, 21):
            collector.record_model_call("TASK-001", "flash", latency_ms=float(i))
        collector.end_task("TASK-001", "complete")

        summary = collector.get_summary()
        flash_stats = summary.model_latency_stats["flash"]

        # P95 of 1-20: index = int(0.95 * 20) = 19, value = sorted[19] = 20
        assert flash_stats.p95_ms == 20.0
        assert flash_stats.avg_ms == 10.5  # (1+2+...+20)/20
        assert flash_stats.min_ms == 1.0
        assert flash_stats.max_ms == 20.0
        assert flash_stats.sample_count == 20

    def test_latency_aggregated_across_tasks(self, collector):
        """Latency stats aggregate across multiple tasks."""
        # Task 1
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=50.0)
        collector.end_task("TASK-001", "complete")

        # Task 2
        collector.start_task("TASK-002")
        collector.record_model_call("TASK-002", "flash", latency_ms=100.0)
        collector.end_task("TASK-002", "complete")

        summary = collector.get_summary()
        flash_stats = summary.model_latency_stats["flash"]

        assert flash_stats.avg_ms == 75.0  # (50+100)/2
        assert flash_stats.sample_count == 2

    def test_empty_summary_has_empty_latency_stats(self, collector):
        """Empty summary has empty model_latency_stats."""
        summary = collector.get_summary()
        assert summary.model_latency_stats == {}

    def test_latency_serialization_roundtrip(self, collector):
        """Latency data survives to_dict/from_dict roundtrip."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=45.5)
        collector.record_model_call("TASK-001", "flash", latency_ms=55.5)
        collector.end_task("TASK-001", "complete")

        # Get the task metrics
        original = collector._completed[0]
        data = original.to_dict()
        restored = TaskMetrics.from_dict(data)

        assert restored.model_latencies == {"flash": [45.5, 55.5]}

    def test_summary_to_dict_includes_latency(self, collector):
        """Summary.to_dict() includes latency stats."""
        collector.start_task("TASK-001")
        collector.record_model_call("TASK-001", "flash", latency_ms=50.0)
        collector.end_task("TASK-001", "complete")

        summary = collector.get_summary()
        data = summary.to_dict()

        assert "model_latency_stats" in data
        assert "flash" in data["model_latency_stats"]
        assert data["model_latency_stats"]["flash"]["avg_ms"] == 50.0


class TestMaxHistoryPruning:
    """Tests for max_history limit and automatic pruning."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_pruning_when_over_limit(self, temp_metrics_file):
        """Completed tasks are pruned when over max_history."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            max_history=3,
            save_debounce_ms=0,  # Disable debouncing for tests
        )

        # Add 5 tasks
        for i in range(5):
            collector.start_task(f"TASK-{i:03d}")
            collector.end_task(f"TASK-{i:03d}", "complete")

        # Should only have last 3
        assert len(collector._completed) == 3
        assert collector._completed[0].task_id == "TASK-002"
        assert collector._completed[1].task_id == "TASK-003"
        assert collector._completed[2].task_id == "TASK-004"

    def test_no_pruning_under_limit(self, temp_metrics_file):
        """No pruning when under max_history."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            max_history=10,
            save_debounce_ms=0,
        )

        for i in range(5):
            collector.start_task(f"TASK-{i:03d}")
            collector.end_task(f"TASK-{i:03d}", "complete")

        assert len(collector._completed) == 5

    def test_zero_max_history_disables_limit(self, temp_metrics_file):
        """max_history=0 means no limit."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            max_history=0,
            save_debounce_ms=0,
        )

        for i in range(100):
            collector.start_task(f"TASK-{i:03d}")
            collector.end_task(f"TASK-{i:03d}", "complete")

        assert len(collector._completed) == 100

    def test_default_max_history(self, temp_metrics_file):
        """Default max_history is 1000."""
        collector = MetricsCollector(str(temp_metrics_file))
        assert collector.max_history == 1000


class TestConfigurableRetryStages:
    """Tests for configurable retry stage names."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_default_retry_stages(self, temp_metrics_file):
        """Default retry stages include 'green' and 'tdd_green'."""
        collector = MetricsCollector(str(temp_metrics_file), save_debounce_ms=0)

        collector.start_task("TASK-001")
        collector.record_retry("TASK-001", "tdd_green")
        collector.record_retry("TASK-001", "GREEN")  # Case insensitive
        collector.record_retry("TASK-001", "tdd_red")  # Should not count

        assert collector._current_tasks["TASK-001"].green_retries == 2

    def test_custom_retry_stages(self, temp_metrics_file):
        """Custom retry_stages override defaults."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            save_debounce_ms=0,
            retry_stages={"red", "build"},
        )

        collector.start_task("TASK-001")
        collector.record_retry("TASK-001", "tdd_red")
        collector.record_retry("TASK-001", "BUILD_STAGE")
        collector.record_retry("TASK-001", "tdd_green")  # Should not count

        assert collector._current_tasks["TASK-001"].green_retries == 2

    def test_empty_retry_stages_no_counting(self, temp_metrics_file):
        """Empty retry_stages means no retries counted."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            save_debounce_ms=0,
            retry_stages=set(),
        )

        collector.start_task("TASK-001")
        collector.record_retry("TASK-001", "tdd_green")
        collector.record_retry("TASK-001", "any_stage")

        assert collector._current_tasks["TASK-001"].green_retries == 0


class TestSaveDebouncing:
    """Tests for save debouncing and file locking."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_debouncing_disabled_saves_immediately(self, temp_metrics_file):
        """save_debounce_ms=0 saves immediately on each call."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            save_debounce_ms=0,
        )

        collector.start_task("TASK-001")
        # File should exist immediately
        assert temp_metrics_file.exists()

        data = json.loads(temp_metrics_file.read_text())
        assert len(data["in_progress_tasks"]) == 1

    def test_flush_forces_save(self, temp_metrics_file):
        """flush() forces immediate save even with debouncing."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            save_debounce_ms=10000,  # Long debounce
        )

        collector.start_task("TASK-001")
        # Force save
        collector.flush()

        assert temp_metrics_file.exists()
        data = json.loads(temp_metrics_file.read_text())
        assert len(data["in_progress_tasks"]) == 1

    def test_end_task_forces_immediate_save(self, temp_metrics_file):
        """end_task forces immediate save regardless of debounce."""
        collector = MetricsCollector(
            str(temp_metrics_file),
            save_debounce_ms=10000,  # Long debounce
        )

        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")

        # File should be updated immediately
        assert temp_metrics_file.exists()
        data = json.loads(temp_metrics_file.read_text())
        assert len(data["completed_tasks"]) == 1
        assert len(data["in_progress_tasks"]) == 0
