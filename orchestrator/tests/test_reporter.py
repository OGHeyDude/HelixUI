"""Tests for observability reporter module."""

import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.observability.reporter import (
    Reporter,
    ExecutionReport,
    _format_duration,
    _format_datetime,
    _format_datetime_short,
    THRESHOLDS,
    STAGE_DISPLAY_NAMES,
)
from orchestrator.observability.metrics import (
    MetricsCollector,
    TaskMetrics,
    MetricsSummary,
)


class TestExecutionReport:
    """Tests for ExecutionReport dataclass."""

    def test_creation_with_all_fields(self):
        """ExecutionReport creates correctly with all fields populated."""
        now = datetime.now()
        since = now - timedelta(hours=1)

        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=4,
            blocked_tasks=1,
            avg_task_duration=120.5,
            avg_stage_durations={"worktree": 5.0, "tdd_green": 80.0},
            total_retries=3,
            model_call_counts={"flash": 10, "pro": 2},
        )

        report = ExecutionReport(
            generated_at=now,
            period_start=since,
            period_end=now,
            summary=summary,
            bottlenecks=["TDD Green is the slowest"],
            recommendations=["Consider smaller tasks"],
            task_details=[{"task_id": "TASK-001", "duration": "2m 0s"}],
        )

        assert report.generated_at == now
        assert report.period_start == since
        assert report.period_end == now
        assert report.summary.total_tasks == 5
        assert len(report.bottlenecks) == 1
        assert len(report.recommendations) == 1
        assert len(report.task_details) == 1

    def test_creation_with_empty_fields(self):
        """ExecutionReport handles empty/default fields."""
        summary = MetricsSummary(
            total_tasks=0,
            completed_tasks=0,
            blocked_tasks=0,
            avg_task_duration=0.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        report = ExecutionReport(
            generated_at=datetime.now(),
            period_start=None,
            period_end=None,
            summary=summary,
        )

        assert report.period_start is None
        assert report.period_end is None
        assert report.bottlenecks == []
        assert report.recommendations == []
        assert report.task_details == []

    def test_to_dict_serialization(self):
        """to_dict produces JSON-serializable output."""
        now = datetime(2026, 1, 15, 14, 30, 0)
        since = datetime(2026, 1, 15, 10, 0, 0)

        summary = MetricsSummary(
            total_tasks=3,
            completed_tasks=2,
            blocked_tasks=1,
            avg_task_duration=150.0,
            avg_stage_durations={"worktree": 10.0},
            total_retries=5,
            model_call_counts={"flash": 6},
        )

        report = ExecutionReport(
            generated_at=now,
            period_start=since,
            period_end=now,
            summary=summary,
            bottlenecks=["Test bottleneck"],
            recommendations=["Test recommendation"],
            task_details=[{"task_id": "TASK-001"}],
        )

        result = report.to_dict()

        assert result["generated_at"] == "2026-01-15 14:30:00"
        assert result["period_start"] == "2026-01-15 10:00:00"
        assert result["period_end"] == "2026-01-15 14:30:00"
        assert result["summary"]["total_tasks"] == 3
        assert result["bottlenecks"] == ["Test bottleneck"]
        assert result["recommendations"] == ["Test recommendation"]
        # Verify JSON serializable
        json.dumps(result)

    def test_to_dict_with_no_period(self):
        """to_dict handles None period_start and period_end."""
        summary = MetricsSummary(
            total_tasks=0,
            completed_tasks=0,
            blocked_tasks=0,
            avg_task_duration=0.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        report = ExecutionReport(
            generated_at=datetime(2026, 1, 15, 14, 30, 0),
            period_start=None,
            period_end=None,
            summary=summary,
        )

        result = report.to_dict()

        assert result["period_start"] is None
        assert result["period_end"] is None
        # Verify JSON serializable
        json.dumps(result)


class TestDurationFormatting:
    """Tests for _format_duration helper."""

    def test_seconds_only(self):
        """Format durations under 60 seconds."""
        assert _format_duration(0) == "0s"
        assert _format_duration(1) == "1s"
        assert _format_duration(45) == "45s"
        assert _format_duration(59) == "59s"

    def test_minutes_and_seconds(self):
        """Format durations with minutes and seconds."""
        assert _format_duration(60) == "1m"
        assert _format_duration(90) == "1m 30s"
        assert _format_duration(272) == "4m 32s"
        assert _format_duration(119) == "1m 59s"
        assert _format_duration(120) == "2m"

    def test_hours_and_minutes(self):
        """Format durations with hours and minutes."""
        assert _format_duration(3600) == "1h"
        assert _format_duration(4500) == "1h 15m"
        assert _format_duration(7200) == "2h"
        assert _format_duration(7320) == "2h 2m"

    def test_negative_duration(self):
        """Negative durations return 0s."""
        assert _format_duration(-10) == "0s"
        assert _format_duration(-100) == "0s"

    def test_fractional_seconds(self):
        """Fractional seconds are truncated."""
        assert _format_duration(45.7) == "45s"
        assert _format_duration(90.9) == "1m 30s"


class TestDatetimeFormatting:
    """Tests for datetime formatting helpers."""

    def test_format_datetime(self):
        """_format_datetime produces expected format."""
        dt = datetime(2026, 1, 15, 14, 30, 45)
        assert _format_datetime(dt) == "2026-01-15 14:30:45"

    def test_format_datetime_short(self):
        """_format_datetime_short produces compact format."""
        dt = datetime(2026, 1, 15, 14, 30, 45)
        assert _format_datetime_short(dt) == "2026-01-15 14:30"


class TestReporterGenerateReport:
    """Tests for Reporter.generate_report method."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    @pytest.fixture
    def reporter(self, temp_metrics_file):
        """Create a Reporter with temporary metrics file."""
        return Reporter(str(temp_metrics_file))

    def test_empty_metrics_markdown(self, reporter):
        """Generate report with no tasks returns empty summary."""
        report = reporter.generate_report(output_format="markdown")

        assert "# Orchestrator Execution Report" in report
        assert "Tasks Completed | 0" in report
        assert "Tasks Blocked | 0" in report
        assert "Total Tasks | 0" in report
        assert "No tasks to analyze" in report

    def test_empty_metrics_json(self, reporter):
        """Generate JSON report with no tasks."""
        report = reporter.generate_report(output_format="json")
        data = json.loads(report)

        assert data["summary"]["total_tasks"] == 0
        assert data["summary"]["completed_tasks"] == 0
        assert data["task_details"] == []
        # Check that no tasks message is present (could have additional text)
        assert any("No tasks to analyze" in r for r in data["recommendations"])

    def test_with_completed_tasks(self, temp_metrics_file):
        """Generate report with completed tasks."""
        # Set up collector with completed task
        collector = MetricsCollector(str(temp_metrics_file))
        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {
            "worktree": 5.0,
            "tdd_green": 30.0,
            "qa": 20.0,
        }
        collector._current_tasks["TASK-001"].green_retries = 1
        collector.end_task("TASK-001", "complete")

        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        assert "Tasks Completed | 1" in report
        assert "TASK-001" in report
        assert "Stage Breakdown" in report

    def test_with_blocked_tasks(self, temp_metrics_file):
        """Generate report with blocked tasks."""
        collector = MetricsCollector(str(temp_metrics_file))
        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {"qa": 15.0}
        collector.end_task(
            "TASK-001",
            "blocked",
            blocked_stage="qa",
            blocked_reason="Quality issues found",
        )

        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        assert "Tasks Blocked | 1" in report
        assert "**blocked**" in report
        assert "Quality issues found" in report
        assert "Blocked Task Details" in report

    def test_since_time_filtering(self, temp_metrics_file):
        """Generate report filters tasks by time."""
        collector = MetricsCollector(str(temp_metrics_file))

        # Old task (outside filter)
        collector.start_task("TASK-OLD")
        collector.end_task("TASK-OLD", "complete")
        collector._completed[0].end_time = datetime(2026, 1, 1)

        # Recent task (inside filter)
        collector.start_task("TASK-NEW")
        collector.end_task("TASK-NEW", "complete")
        collector._completed[1].end_time = datetime(2026, 1, 15, 12, 0, 0)

        reporter = Reporter(str(temp_metrics_file))
        since = datetime(2026, 1, 10)
        report = reporter.generate_report(since=since, output_format="json")
        data = json.loads(report)

        assert data["summary"]["total_tasks"] == 1
        assert data["task_details"][0]["task_id"] == "TASK-NEW"

    def test_markdown_format_structure(self, temp_metrics_file):
        """Markdown report has expected sections."""
        collector = MetricsCollector(str(temp_metrics_file))
        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {
            "worktree": 5.0,
            "tdd_green": 30.0,
        }
        collector._current_tasks["TASK-001"].model_calls = {"flash": 3}
        collector.end_task("TASK-001", "complete")

        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        # Check required sections
        assert "# Orchestrator Execution Report" in report
        assert "**Generated:**" in report
        assert "## Summary" in report
        assert "## Stage Breakdown" in report
        assert "## Task Details" in report
        assert "### Model Usage" in report
        assert "*Report generated by H-Claude Orchestrator*" in report

    def test_json_format_structure(self, temp_metrics_file):
        """JSON report has expected structure."""
        collector = MetricsCollector(str(temp_metrics_file))
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")

        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="json")
        data = json.loads(report)

        assert "generated_at" in data
        assert "period_start" in data
        assert "period_end" in data
        assert "summary" in data
        assert "bottlenecks" in data
        assert "recommendations" in data
        assert "task_details" in data

    def test_invalid_format_raises(self, reporter):
        """Invalid output format raises ValueError."""
        with pytest.raises(ValueError, match="Unknown output format"):
            reporter.generate_report(output_format="xml")


class TestBottleneckIdentification:
    """Tests for Reporter._identify_bottlenecks method."""

    @pytest.fixture
    def reporter(self, tmp_path):
        """Create a Reporter with temporary metrics file."""
        return Reporter(str(tmp_path / "metrics.json"))

    def test_identifies_top_3_slowest(self, reporter):
        """Identifies top 3 slowest stages."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=5,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={
                "worktree": 5.0,
                "tdd_red": 15.0,
                "tdd_green": 50.0,
                "qa": 25.0,
                "merge": 5.0,
            },
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert len(bottlenecks) == 3
        # Should be ordered by duration (descending)
        assert "TDD Green" in bottlenecks[0]
        assert "QA Review" in bottlenecks[1]
        assert "TDD Red" in bottlenecks[2]

    def test_single_stage(self, reporter):
        """Handles single stage edge case."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=30.0,
            avg_stage_durations={"worktree": 30.0},
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert len(bottlenecks) == 1
        assert "Worktree Setup" in bottlenecks[0]
        assert "100%" in bottlenecks[0]

    def test_equal_durations(self, reporter):
        """Handles stages with equal durations."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=60.0,
            avg_stage_durations={
                "worktree": 20.0,
                "tdd_green": 20.0,
                "qa": 20.0,
            },
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert len(bottlenecks) == 3
        # Each should show 33%
        for bottleneck in bottlenecks:
            assert "33%" in bottleneck

    def test_percentage_calculation(self, reporter):
        """Percentage calculations are correct."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={
                "tdd_green": 70.0,  # 70%
                "qa": 30.0,  # 30%
            },
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert "70%" in bottlenecks[0]
        assert "30%" in bottlenecks[1]

    def test_empty_stages(self, reporter):
        """Returns empty list when no stage durations."""
        summary = MetricsSummary(
            total_tasks=0,
            completed_tasks=0,
            blocked_tasks=0,
            avg_task_duration=0.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert bottlenecks == []

    def test_unknown_stage_name(self, reporter):
        """Unknown stage names are displayed as-is."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=50.0,
            avg_stage_durations={"custom_stage": 50.0},
            total_retries=0,
            model_call_counts={},
        )

        bottlenecks = reporter._identify_bottlenecks(summary)

        assert "custom_stage" in bottlenecks[0]


class TestRecommendations:
    """Tests for Reporter._generate_recommendations method."""

    @pytest.fixture
    def reporter(self, tmp_path):
        """Create a Reporter with temporary metrics file."""
        return Reporter(str(tmp_path / "metrics.json"))

    def test_high_retry_rate(self, reporter):
        """Recommends action when retry rate is high."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=5,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={},
            total_retries=15,  # 3.0 avg per task (> 2.0 threshold)
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert any("retry" in r.lower() for r in recommendations)
        assert any("3.0" in r for r in recommendations)

    def test_slow_tdd_green_recommendation(self, reporter):
        """Recommends action when TDD green phase is slow."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=5,
            blocked_tasks=0,
            avg_task_duration=200.0,
            avg_stage_durations={"tdd_green": 90.0},  # > 60s threshold
            total_retries=0,
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert any("TDD green phase" in r for r in recommendations)
        assert any("1m 30s" in r for r in recommendations)

    def test_slow_qa_recommendation(self, reporter):
        """Recommends action when QA phase is slow."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=5,
            blocked_tasks=0,
            avg_task_duration=150.0,
            avg_stage_durations={"qa": 60.0},  # > 45s threshold
            total_retries=0,
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert any("QA stage" in r for r in recommendations)

    def test_high_block_rate(self, reporter):
        """Recommends action when block rate is high."""
        summary = MetricsSummary(
            total_tasks=10,
            completed_tasks=7,
            blocked_tasks=3,  # 30% (> 20% threshold)
            avg_task_duration=100.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert any("block rate" in r.lower() for r in recommendations)
        assert any("30%" in r for r in recommendations)

    def test_stage_dominance(self, reporter):
        """Recommends action when one stage dominates execution time."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=5,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={
                "tdd_green": 50.0,  # 50% (> 40% threshold)
                "worktree": 30.0,
                "qa": 20.0,
            },
            total_retries=0,
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert any("50%" in r and "execution time" in r for r in recommendations)

    def test_no_recommendations_healthy_metrics(self, reporter):
        """Returns healthy message when all metrics look good."""
        summary = MetricsSummary(
            total_tasks=10,
            completed_tasks=9,
            blocked_tasks=1,  # 10% (< 20% threshold)
            avg_task_duration=100.0,
            avg_stage_durations={
                "tdd_green": 30.0,  # < 60s threshold, 30% of total
                "qa": 20.0,  # < 45s threshold, 20% of total
                "worktree": 30.0,  # 30% of total
                "merge": 20.0,  # 20% of total - all stages < 40% threshold
            },
            total_retries=10,  # 1.0 avg per task (< 2.0 threshold)
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert len(recommendations) == 1
        assert "healthy" in recommendations[0].lower()

    def test_no_tasks_recommendation(self, reporter):
        """Returns appropriate message when no tasks."""
        summary = MetricsSummary(
            total_tasks=0,
            completed_tasks=0,
            blocked_tasks=0,
            avg_task_duration=0.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        assert "No tasks to analyze" in recommendations[0]

    def test_blocked_stage_pattern(self, reporter):
        """Recommends action when multiple tasks block at same stage."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=2,
            blocked_tasks=3,
            avg_task_duration=100.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        tasks = [
            TaskMetrics(
                task_id="TASK-001",
                start_time=datetime.now(),
                final_status="blocked",
                blocked_stage="qa",
            ),
            TaskMetrics(
                task_id="TASK-002",
                start_time=datetime.now(),
                final_status="blocked",
                blocked_stage="qa",
            ),
            TaskMetrics(
                task_id="TASK-003",
                start_time=datetime.now(),
                final_status="blocked",
                blocked_stage="tdd_green",
            ),
        ]

        recommendations = reporter._generate_recommendations(summary, [], tasks)

        # Should mention QA stage blocking 2 tasks
        assert any("2 tasks blocked" in r and "QA" in r for r in recommendations)

    def test_multiple_recommendations(self, reporter):
        """Multiple issues generate multiple recommendations."""
        summary = MetricsSummary(
            total_tasks=5,
            completed_tasks=2,
            blocked_tasks=3,  # 60% block rate
            avg_task_duration=100.0,
            avg_stage_durations={
                "tdd_green": 90.0,  # Slow green phase
            },
            total_retries=20,  # 4.0 avg retries
            model_call_counts={},
        )

        recommendations = reporter._generate_recommendations(summary, [], [])

        # Should have at least 3 recommendations
        assert len(recommendations) >= 3
        assert any("retry" in r.lower() for r in recommendations)
        assert any("block rate" in r.lower() for r in recommendations)
        assert any("TDD green" in r for r in recommendations)


class TestBuildTaskDetails:
    """Tests for Reporter._build_task_details method."""

    @pytest.fixture
    def reporter(self, tmp_path):
        """Create a Reporter with temporary metrics file."""
        return Reporter(str(tmp_path / "metrics.json"))

    def test_task_details_structure(self, reporter):
        """Task details have expected fields."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        now = datetime.now()
        tasks = [
            TaskMetrics(
                task_id="TASK-001",
                start_time=now - timedelta(seconds=100),
                end_time=now,
                stage_durations={"tdd_green": 50.0, "qa": 30.0},
                green_retries=2,
                final_status="complete",
            ),
        ]

        details = reporter._build_task_details(tasks, summary)

        assert len(details) == 1
        assert details[0]["task_id"] == "TASK-001"
        assert details[0]["status"] == "complete"
        assert details[0]["duration"] == "1m 40s"
        assert details[0]["retries"] == 2
        assert details[0]["bottleneck_stage"] == "TDD Green (Implementation)"

    def test_blocked_task_details(self, reporter):
        """Blocked tasks include blocked_reason."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=0,
            blocked_tasks=1,
            avg_task_duration=50.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        now = datetime.now()
        tasks = [
            TaskMetrics(
                task_id="TASK-001",
                start_time=now - timedelta(seconds=50),
                end_time=now,
                stage_durations={"qa": 50.0},
                final_status="blocked",
                blocked_stage="qa",
                blocked_reason="Code quality issues",
            ),
        ]

        details = reporter._build_task_details(tasks, summary)

        assert details[0]["blocked_reason"] == "Code quality issues"

    def test_tasks_sorted_by_duration(self, reporter):
        """Tasks are sorted by duration descending."""
        summary = MetricsSummary(
            total_tasks=3,
            completed_tasks=3,
            blocked_tasks=0,
            avg_task_duration=100.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        now = datetime.now()
        tasks = [
            TaskMetrics(
                task_id="TASK-SHORT",
                start_time=now - timedelta(seconds=30),
                end_time=now,
                final_status="complete",
            ),
            TaskMetrics(
                task_id="TASK-LONG",
                start_time=now - timedelta(seconds=200),
                end_time=now,
                final_status="complete",
            ),
            TaskMetrics(
                task_id="TASK-MEDIUM",
                start_time=now - timedelta(seconds=100),
                end_time=now,
                final_status="complete",
            ),
        ]

        details = reporter._build_task_details(tasks, summary)

        assert details[0]["task_id"] == "TASK-LONG"
        assert details[1]["task_id"] == "TASK-MEDIUM"
        assert details[2]["task_id"] == "TASK-SHORT"

    def test_empty_tasks(self, reporter):
        """Returns empty list for empty task list."""
        summary = MetricsSummary(
            total_tasks=0,
            completed_tasks=0,
            blocked_tasks=0,
            avg_task_duration=0.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        details = reporter._build_task_details([], summary)

        assert details == []

    def test_no_stage_durations(self, reporter):
        """Handles task with no stage durations."""
        summary = MetricsSummary(
            total_tasks=1,
            completed_tasks=1,
            blocked_tasks=0,
            avg_task_duration=50.0,
            avg_stage_durations={},
            total_retries=0,
            model_call_counts={},
        )

        now = datetime.now()
        tasks = [
            TaskMetrics(
                task_id="TASK-001",
                start_time=now - timedelta(seconds=50),
                end_time=now,
                stage_durations={},
                final_status="complete",
            ),
        ]

        details = reporter._build_task_details(tasks, summary)

        assert details[0]["bottleneck_stage"] is None


class TestIntegration:
    """Integration tests for full reporter flow."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_full_flow_markdown(self, temp_metrics_file):
        """Full flow: create metrics, generate markdown report."""
        # Set up collector and add tasks
        collector = MetricsCollector(str(temp_metrics_file))

        # Complete task
        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {
            "worktree": 5.0,
            "tdd_green": 45.0,
            "qa": 25.0,
        }
        collector._current_tasks["TASK-001"].green_retries = 2
        collector._current_tasks["TASK-001"].model_calls = {"flash": 5, "pro": 1}
        collector.end_task("TASK-001", "complete")

        # Blocked task
        collector.start_task("TASK-002")
        collector._current_tasks["TASK-002"].stage_durations = {
            "worktree": 3.0,
            "qa": 15.0,
        }
        collector.end_task(
            "TASK-002",
            "blocked",
            blocked_stage="qa",
            blocked_reason="Quality check failed",
        )

        # Generate report
        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        # Verify report content
        assert "# Orchestrator Execution Report" in report
        assert "Tasks Completed | 1" in report
        assert "Tasks Blocked | 1" in report
        assert "Total Tasks | 2" in report
        assert "TASK-001" in report
        assert "TASK-002" in report
        assert "Quality check failed" in report
        assert "Stage Breakdown" in report
        assert "Model Usage" in report
        assert "flash | 5" in report

    def test_full_flow_json(self, temp_metrics_file):
        """Full flow: create metrics, generate JSON report."""
        collector = MetricsCollector(str(temp_metrics_file))

        collector.start_task("TASK-001")
        collector._current_tasks["TASK-001"].stage_durations = {
            "worktree": 5.0,
            "tdd_green": 70.0,  # Trigger slow TDD green recommendation
        }
        collector._current_tasks["TASK-001"].green_retries = 5  # 5 retries for 1 task
        collector.end_task("TASK-001", "complete")

        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="json")
        data = json.loads(report)

        # Verify JSON structure
        assert data["summary"]["total_tasks"] == 1
        assert data["summary"]["completed_tasks"] == 1
        assert data["summary"]["total_retries"] == 5
        assert len(data["task_details"]) == 1
        assert data["task_details"][0]["task_id"] == "TASK-001"

        # Verify recommendations (high retry + slow TDD green)
        assert len(data["recommendations"]) >= 2

    def test_since_filtering_integration(self, temp_metrics_file):
        """Integration test for time-based filtering."""
        collector = MetricsCollector(str(temp_metrics_file))

        # Old task
        collector.start_task("TASK-OLD")
        collector.end_task("TASK-OLD", "complete")
        collector._completed[0].end_time = datetime(2026, 1, 1, 12, 0, 0)

        # Recent tasks
        collector.start_task("TASK-RECENT-1")
        collector.end_task("TASK-RECENT-1", "complete")
        collector._completed[1].end_time = datetime(2026, 1, 15, 10, 0, 0)

        collector.start_task("TASK-RECENT-2")
        collector.end_task("TASK-RECENT-2", "blocked")
        collector._completed[2].end_time = datetime(2026, 1, 15, 11, 0, 0)

        # Generate report for last week only
        reporter = Reporter(str(temp_metrics_file))
        since = datetime(2026, 1, 10)
        report = reporter.generate_report(since=since, output_format="json")
        data = json.loads(report)

        # Only recent tasks included
        assert data["summary"]["total_tasks"] == 2
        task_ids = [t["task_id"] for t in data["task_details"]]
        assert "TASK-OLD" not in task_ids
        assert "TASK-RECENT-1" in task_ids
        assert "TASK-RECENT-2" in task_ids

    def test_empty_collector_integration(self, temp_metrics_file):
        """Integration test with no historical data."""
        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="json")
        data = json.loads(report)

        assert data["summary"]["total_tasks"] == 0
        assert data["task_details"] == []
        # Check that no tasks message is present (could have additional text)
        assert any("No tasks to analyze" in r for r in data["recommendations"])


class TestComputeSummary:
    """Tests for Reporter._compute_summary method."""

    @pytest.fixture
    def reporter(self, tmp_path):
        """Create a Reporter with temporary metrics file."""
        return Reporter(str(tmp_path / "metrics.json"))

    def test_compute_summary_empty(self, reporter):
        """Compute summary with empty task list."""
        summary = reporter._compute_summary([])

        assert summary.total_tasks == 0
        assert summary.completed_tasks == 0
        assert summary.blocked_tasks == 0
        assert summary.avg_task_duration == 0.0
        assert summary.avg_stage_durations == {}
        assert summary.total_retries == 0
        assert summary.model_call_counts == {}

    def test_compute_summary_aggregates(self, reporter):
        """Compute summary aggregates correctly."""
        now = datetime.now()

        tasks = [
            TaskMetrics(
                task_id="TASK-001",
                start_time=now - timedelta(seconds=100),
                end_time=now,
                stage_durations={"worktree": 10.0, "tdd_green": 60.0},
                green_retries=2,
                model_calls={"flash": 3},
                final_status="complete",
            ),
            TaskMetrics(
                task_id="TASK-002",
                start_time=now - timedelta(seconds=200),
                end_time=now,
                stage_durations={"worktree": 20.0, "tdd_green": 80.0},
                green_retries=3,
                model_calls={"flash": 2, "pro": 1},
                final_status="blocked",
            ),
        ]

        summary = reporter._compute_summary(tasks)

        assert summary.total_tasks == 2
        assert summary.completed_tasks == 1
        assert summary.blocked_tasks == 1
        # avg_task_duration is computed from completed tasks only to avoid skew
        assert summary.avg_task_duration == 100.0  # Only TASK-001 (complete)
        assert summary.avg_stage_durations["worktree"] == 15.0  # (10 + 20) / 2
        assert summary.avg_stage_durations["tdd_green"] == 70.0  # (60 + 80) / 2
        assert summary.total_retries == 5
        assert summary.model_call_counts == {"flash": 5, "pro": 1}


class TestFilterTasks:
    """Tests for Reporter._filter_tasks method."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_filter_all_tasks(self, temp_metrics_file):
        """Filter with since=None returns all tasks."""
        collector = MetricsCollector(str(temp_metrics_file))
        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")
        collector.start_task("TASK-002")
        collector.end_task("TASK-002", "complete")

        reporter = Reporter(str(temp_metrics_file))
        tasks = reporter._filter_tasks(None)

        assert len(tasks) == 2

    def test_filter_by_time(self, temp_metrics_file):
        """Filter by since time excludes old tasks."""
        collector = MetricsCollector(str(temp_metrics_file))

        collector.start_task("TASK-OLD")
        collector.end_task("TASK-OLD", "complete")
        collector._completed[0].end_time = datetime(2026, 1, 1)

        collector.start_task("TASK-NEW")
        collector.end_task("TASK-NEW", "complete")
        collector._completed[1].end_time = datetime(2026, 1, 15)

        reporter = Reporter(str(temp_metrics_file))
        tasks = reporter._filter_tasks(datetime(2026, 1, 10))

        assert len(tasks) == 1
        assert tasks[0].task_id == "TASK-NEW"

    def test_filter_excludes_no_end_time(self, temp_metrics_file):
        """Tasks without end_time are excluded from filtered results."""
        collector = MetricsCollector(str(temp_metrics_file))

        collector.start_task("TASK-001")
        collector.end_task("TASK-001", "complete")
        collector._completed[0].end_time = datetime(2026, 1, 15)

        # Manually add a task without end_time
        collector._completed.append(
            TaskMetrics(
                task_id="TASK-NO-END",
                start_time=datetime(2026, 1, 15),
                end_time=None,
            )
        )

        reporter = Reporter(str(temp_metrics_file))
        tasks = reporter._filter_tasks(datetime(2026, 1, 10))

        assert len(tasks) == 1
        assert tasks[0].task_id == "TASK-001"


class TestMarkdownFormatting:
    """Tests for markdown formatting edge cases."""

    @pytest.fixture
    def temp_metrics_file(self, tmp_path):
        """Create a temporary metrics file path."""
        return tmp_path / ".claude" / "metrics.json"

    def test_period_all_time(self, temp_metrics_file):
        """Markdown shows 'All time' when no since filter."""
        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        assert "**Period:** All time" in report

    def test_period_with_date_range(self, temp_metrics_file):
        """Markdown shows date range when since filter provided."""
        reporter = Reporter(str(temp_metrics_file))
        since = datetime(2026, 1, 15, 10, 0, 0)
        report = reporter.generate_report(since=since, output_format="markdown")

        assert "**Period:** 2026-01-15 10:00" in report

    def test_no_model_usage_section(self, temp_metrics_file):
        """No model usage section when no model calls."""
        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        assert "### Model Usage" not in report

    def test_no_bottlenecks_section(self, temp_metrics_file):
        """No bottlenecks section when no stage data."""
        reporter = Reporter(str(temp_metrics_file))
        report = reporter.generate_report(output_format="markdown")

        assert "## Bottlenecks" not in report
        assert "## Stage Breakdown" not in report
