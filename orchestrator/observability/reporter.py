"""Report generation module for H-Claude Orchestrator observability.

Generates execution performance reports from collected metrics including:
- Task completion statistics
- Stage-level timing breakdown
- Bottleneck identification
- Actionable recommendations

Used by `hc report` CLI command.

See ADR-008 for architectural decisions.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from orchestrator.observability.metrics import MetricsCollector, MetricsSummary, TaskMetrics

logger = logging.getLogger(__name__)


def _format_duration(seconds: float) -> str:
    """Format duration in human-readable form.

    Args:
        seconds: Duration in seconds.

    Returns:
        Human-readable string (e.g., "4m 32s", "1h 15m", "45s").
    """
    if seconds < 0:
        return "0s"

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)

    if hours > 0:
        if minutes > 0:
            return f"{hours}h {minutes}m"
        return f"{hours}h"
    elif minutes > 0:
        if secs > 0:
            return f"{minutes}m {secs}s"
        return f"{minutes}m"
    else:
        return f"{secs}s"


def _format_datetime(dt: datetime) -> str:
    """Format datetime for display."""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _format_datetime_short(dt: datetime) -> str:
    """Format datetime for compact display."""
    return dt.strftime("%Y-%m-%d %H:%M")


# Default thresholds for recommendations
DEFAULT_THRESHOLDS = {
    "high_retry_avg": 2.0,  # Average retries above this triggers recommendation
    "slow_green_phase_secs": 60,  # TDD green phase above this is slow
    "slow_qa_phase_secs": 45,  # QA phase above this is slow
    "high_block_rate": 0.2,  # >20% blocked tasks triggers recommendation
    "stage_dominance_pct": 40,  # Stage taking >40% of time is a bottleneck
}

# Default human-readable stage names
DEFAULT_STAGE_DISPLAY_NAMES = {
    "worktree": "Worktree Setup",
    "tdd_red": "TDD Red (Write Tests)",
    "tdd_green": "TDD Green (Implementation)",
    "tdd_refactor": "TDD Refactor",
    "qa": "QA Review",
    "dna": "DNA Validation",
    "merge": "Merge",
    "memory": "Memory Update",
    "cleanup": "Cleanup",
}

# Minimum blocked tasks at same stage to report as pattern
MIN_BLOCKED_STAGE_PATTERN = 2

# Backward compatibility aliases
THRESHOLDS = DEFAULT_THRESHOLDS
STAGE_DISPLAY_NAMES = DEFAULT_STAGE_DISPLAY_NAMES


@dataclass
class ExecutionReport:
    """Report for a single execution run or time period.

    Attributes:
        generated_at: When this report was generated.
        period_start: Start of the reporting period (None if all time).
        period_end: End of the reporting period.
        summary: Aggregate metrics summary.
        bottlenecks: Stages that took longest (with descriptions).
        recommendations: Improvement suggestions based on analysis.
        task_details: Per-task breakdown with timing info.
    """

    generated_at: datetime
    period_start: Optional[datetime]
    period_end: Optional[datetime]
    summary: MetricsSummary
    bottlenecks: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    task_details: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to JSON-serializable dictionary."""
        return {
            "generated_at": _format_datetime(self.generated_at),
            "period_start": _format_datetime(self.period_start) if self.period_start else None,
            "period_end": _format_datetime(self.period_end) if self.period_end else None,
            "summary": self.summary.to_dict(),
            "bottlenecks": self.bottlenecks,
            "recommendations": self.recommendations,
            "task_details": self.task_details,
        }


class Reporter:
    """Generate execution performance reports.

    Analyzes collected metrics to identify bottlenecks, calculate statistics,
    and generate actionable recommendations.

    Used by `hc report` CLI command.

    Example:
        reporter = Reporter()
        report_md = reporter.generate_report(output_format="markdown")
        print(report_md)

        # With time filter
        since = datetime.now() - timedelta(hours=24)
        report_md = reporter.generate_report(since=since)
    """

    def __init__(
        self,
        metrics_path: Optional[str] = None,
        thresholds: Optional[dict] = None,
        stage_display_names: Optional[dict[str, str]] = None,
    ) -> None:
        """Initialize Reporter.

        Args:
            metrics_path: Path to metrics JSON file. Defaults to .claude/metrics.json.
            thresholds: Custom thresholds for recommendations. Merged with defaults.
            stage_display_names: Custom stage display names. Merged with defaults.
        """
        self.collector = MetricsCollector(metrics_path)
        # Merge custom thresholds with defaults
        self.thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self.stage_display_names = {**DEFAULT_STAGE_DISPLAY_NAMES, **(stage_display_names or {})}

    def generate_report(
        self,
        since: Optional[datetime] = None,
        output_format: str = "markdown",
    ) -> str:
        """Generate execution report.

        Args:
            since: Only include tasks completed after this time.
                   Default: all tasks.
            output_format: "markdown" or "json"

        Returns:
            Formatted report string.

        Raises:
            ValueError: If output_format is not recognized.
        """
        if output_format not in ("markdown", "json"):
            raise ValueError(f"Unknown output format: {output_format}")

        # Filter tasks by time period
        tasks = self._filter_tasks(since)

        # Compute summary from filtered tasks
        summary = self._compute_summary(tasks)

        # Identify bottlenecks
        bottlenecks = self._identify_bottlenecks(summary)

        # Generate recommendations
        recommendations = self._generate_recommendations(summary, bottlenecks, tasks)

        # Build task details
        task_details = self._build_task_details(tasks, summary)

        # Create report
        report = ExecutionReport(
            generated_at=datetime.now(),
            period_start=since,
            period_end=datetime.now(),
            summary=summary,
            bottlenecks=bottlenecks,
            recommendations=recommendations,
            task_details=task_details,
        )

        # Format output
        if output_format == "json":
            return self._format_json(report)
        return self._format_markdown(report)

    def _filter_tasks(self, since: Optional[datetime]) -> list[TaskMetrics]:
        """Filter completed tasks by time period.

        Args:
            since: Only include tasks completed after this time.

        Returns:
            List of TaskMetrics matching the filter.
        """
        # Access completed tasks via public accessor
        all_tasks = self.collector.get_completed_tasks()

        if since is None:
            return all_tasks

        return [
            task for task in all_tasks
            if task.end_time and task.end_time >= since
        ]

    def _compute_summary(self, tasks: list[TaskMetrics]) -> MetricsSummary:
        """Compute summary statistics from filtered tasks.

        Args:
            tasks: List of TaskMetrics to summarize.

        Returns:
            MetricsSummary with aggregate statistics.

        Note:
            avg_task_duration is computed from completed tasks only to avoid
            skew from blocked tasks which may have incomplete durations.
        """
        if not tasks:
            return MetricsSummary(
                total_tasks=0,
                completed_tasks=0,
                blocked_tasks=0,
                avg_task_duration=0.0,
                avg_stage_durations={},
                total_retries=0,
                model_call_counts={},
            )

        total_tasks = len(tasks)
        completed_task_list = [t for t in tasks if t.final_status == "complete"]
        blocked_task_list = [t for t in tasks if t.final_status == "blocked"]
        completed_tasks = len(completed_task_list)
        blocked_tasks = len(blocked_task_list)

        # Average task duration from completed tasks only (avoids skew from blocked)
        if completed_task_list:
            completed_duration = sum(t.total_duration for t in completed_task_list)
            avg_task_duration = completed_duration / completed_tasks
        else:
            # Fallback to all tasks if none completed
            total_duration = sum(t.total_duration for t in tasks)
            avg_task_duration = total_duration / total_tasks

        # Average stage durations (from all tasks for stage-level analysis)
        stage_totals: dict[str, float] = {}
        stage_counts: dict[str, int] = {}
        for task in tasks:
            for stage, duration in task.stage_durations.items():
                stage_totals[stage] = stage_totals.get(stage, 0) + duration
                stage_counts[stage] = stage_counts.get(stage, 0) + 1

        avg_stage_durations = {
            stage: stage_totals[stage] / stage_counts[stage]
            for stage in stage_totals
        }

        # Total retries
        total_retries = sum(t.green_retries for t in tasks)

        # Aggregate model calls
        model_call_counts: dict[str, int] = {}
        for task in tasks:
            for model, count in task.model_calls.items():
                model_call_counts[model] = model_call_counts.get(model, 0) + count

        return MetricsSummary(
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            blocked_tasks=blocked_tasks,
            avg_task_duration=avg_task_duration,
            avg_stage_durations=avg_stage_durations,
            total_retries=total_retries,
            model_call_counts=model_call_counts,
        )

    def _identify_bottlenecks(self, summary: MetricsSummary) -> list[str]:
        """Identify which stages are taking the longest.

        Args:
            summary: Aggregate metrics summary.

        Returns:
            List of bottleneck descriptions (top 3 slowest stages).
        """
        if not summary.avg_stage_durations:
            return []

        # Sort stages by average duration (descending)
        sorted_stages = sorted(
            summary.avg_stage_durations.items(),
            key=lambda x: x[1],
            reverse=True,
        )

        # Calculate total stage time for percentage
        total_stage_time = sum(summary.avg_stage_durations.values())

        bottlenecks = []
        for stage, duration in sorted_stages[:3]:  # Top 3
            if total_stage_time > 0:
                pct = (duration / total_stage_time) * 100
                display_name = self.stage_display_names.get(stage, stage)
                bottlenecks.append(
                    f"{display_name} is the slowest (avg {_format_duration(duration)}, {pct:.0f}% of total)"
                )

        return bottlenecks

    def _generate_recommendations(
        self,
        summary: MetricsSummary,
        bottlenecks: list[str],
        tasks: list[TaskMetrics],
    ) -> list[str]:
        """Generate improvement recommendations.

        Analyzes metrics to provide actionable suggestions for improving
        execution efficiency.

        Args:
            summary: Aggregate metrics summary.
            bottlenecks: Identified bottleneck stages.
            tasks: List of TaskMetrics for detailed analysis.

        Returns:
            List of recommendation strings.

        Examples:
        - "TDD green phase averaging 45s, consider simpler tests"
        - "High retry count (avg 3.2), review test stability"
        - "QA stage takes 30% of time, consider lighter validation"
        """
        recommendations = []

        if summary.total_tasks == 0:
            return ["No tasks to analyze. Run some tasks first."]

        # Check retry rate
        avg_retries = summary.total_retries / summary.total_tasks
        if avg_retries >= self.thresholds["high_retry_avg"]:
            recommendations.append(
                f"High retry count (avg {avg_retries:.1f} per task). "
                "Review test stability and implementation approach."
            )

        # Check TDD green phase duration
        green_duration = summary.avg_stage_durations.get("tdd_green", 0)
        if green_duration > self.thresholds["slow_green_phase_secs"]:
            recommendations.append(
                f"TDD green phase averaging {_format_duration(green_duration)}. "
                "Consider breaking down tasks into smaller units or simplifying tests."
            )

        # Check QA phase duration
        qa_duration = summary.avg_stage_durations.get("qa", 0)
        if qa_duration > self.thresholds["slow_qa_phase_secs"]:
            recommendations.append(
                f"QA stage averaging {_format_duration(qa_duration)}. "
                "Consider lighter validation for straightforward changes."
            )

        # Check block rate
        if summary.total_tasks > 0:
            block_rate = summary.blocked_tasks / summary.total_tasks
            if block_rate >= self.thresholds["high_block_rate"]:
                recommendations.append(
                    f"High block rate ({block_rate:.0%}). "
                    "Review task definitions and acceptance criteria for clarity."
                )

        # Check for stage dominance
        if summary.avg_stage_durations:
            total_stage_time = sum(summary.avg_stage_durations.values())
            for stage, duration in summary.avg_stage_durations.items():
                if total_stage_time > 0:
                    pct = (duration / total_stage_time) * 100
                    if pct > self.thresholds["stage_dominance_pct"]:
                        display_name = self.stage_display_names.get(stage, stage)
                        recommendations.append(
                            f"{display_name} takes {pct:.0f}% of execution time. "
                            "Consider optimization or parallelization if possible."
                        )

        # Check for common blocked stages
        blocked_stages: dict[str, int] = {}
        for task in tasks:
            if task.final_status == "blocked" and task.blocked_stage:
                blocked_stages[task.blocked_stage] = (
                    blocked_stages.get(task.blocked_stage, 0) + 1
                )

        if blocked_stages:
            most_blocked = max(blocked_stages.items(), key=lambda x: x[1])
            stage_name, count = most_blocked
            if count >= MIN_BLOCKED_STAGE_PATTERN:
                display_name = self.stage_display_names.get(stage_name, stage_name)
                recommendations.append(
                    f"{count} tasks blocked at {display_name} stage. "
                    "Investigate common failure patterns."
                )

        # General recommendation if everything looks good
        if not recommendations:
            recommendations.append(
                "Execution metrics look healthy. Continue monitoring for trends."
            )

        return recommendations

    def _build_task_details(
        self,
        tasks: list[TaskMetrics],
        summary: MetricsSummary,
    ) -> list[dict]:
        """Build per-task detail records.

        Args:
            tasks: List of TaskMetrics.
            summary: Summary for context.

        Returns:
            List of task detail dictionaries.
        """
        details = []

        for task in tasks:
            # Find the slowest stage for this task
            bottleneck_stage = None
            if task.stage_durations:
                bottleneck_stage = max(
                    task.stage_durations.items(),
                    key=lambda x: x[1],
                )[0]

            detail = {
                "task_id": task.task_id,
                "status": task.final_status,
                "duration": _format_duration(task.total_duration),
                "duration_secs": round(task.total_duration, 2),
                "bottleneck_stage": self.stage_display_names.get(
                    bottleneck_stage, bottleneck_stage
                ) if bottleneck_stage else None,
                "retries": task.green_retries,
                "blocked_reason": task.blocked_reason,
            }
            details.append(detail)

        # Sort by duration (slowest first)
        details.sort(key=lambda x: x["duration_secs"], reverse=True)

        return details

    def _format_markdown(self, report: ExecutionReport) -> str:
        """Format report as markdown.

        Args:
            report: ExecutionReport to format.

        Returns:
            Markdown-formatted report string.

        Format:
        # Orchestrator Execution Report

        **Generated:** 2026-01-15 14:32:00
        **Period:** 2026-01-15 09:00 - 14:32

        ## Summary
        | Metric | Value |
        |--------|-------|
        | Tasks Completed | 12 |
        | Tasks Blocked | 2 |
        | Avg Task Duration | 4m 32s |
        | Total Retries | 8 |

        ## Stage Breakdown
        | Stage | Avg Duration | % of Total |
        |-------|--------------|------------|
        | tdd_green | 45s | 35% |
        | qa | 28s | 22% |
        ...

        ## Bottlenecks
        - TDD Green phase is the slowest (avg 45s)

        ## Recommendations
        - Consider parallelizing independent tasks

        ## Task Details
        | Task | Duration | Status | Bottleneck Stage |
        |------|----------|--------|------------------|
        ...
        """
        lines = []

        # Header
        lines.append("# Orchestrator Execution Report")
        lines.append("")
        lines.append(f"**Generated:** {_format_datetime(report.generated_at)}")

        if report.period_start:
            lines.append(
                f"**Period:** {_format_datetime_short(report.period_start)} - "
                f"{_format_datetime_short(report.period_end)}"
            )
        else:
            lines.append("**Period:** All time")

        lines.append("")

        # Summary section
        lines.append("## Summary")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        lines.append(f"| Tasks Completed | {report.summary.completed_tasks} |")
        lines.append(f"| Tasks Blocked | {report.summary.blocked_tasks} |")
        lines.append(f"| Total Tasks | {report.summary.total_tasks} |")
        lines.append(
            f"| Avg Task Duration | {_format_duration(report.summary.avg_task_duration)} |"
        )
        lines.append(f"| Total Retries | {report.summary.total_retries} |")
        lines.append("")

        # Model calls if any
        if report.summary.model_call_counts:
            lines.append("### Model Usage")
            lines.append("")
            lines.append("| Model | Calls |")
            lines.append("|-------|-------|")
            for model, count in sorted(report.summary.model_call_counts.items()):
                lines.append(f"| {model} | {count} |")
            lines.append("")

        # Stage breakdown
        if report.summary.avg_stage_durations:
            lines.append("## Stage Breakdown")
            lines.append("")
            lines.append("| Stage | Avg Duration | % of Total |")
            lines.append("|-------|--------------|------------|")

            total_stage_time = sum(report.summary.avg_stage_durations.values())

            # Sort stages by duration (descending)
            sorted_stages = sorted(
                report.summary.avg_stage_durations.items(),
                key=lambda x: x[1],
                reverse=True,
            )

            for stage, duration in sorted_stages:
                display_name = self.stage_display_names.get(stage, stage)
                pct = (duration / total_stage_time * 100) if total_stage_time > 0 else 0
                lines.append(
                    f"| {display_name} | {_format_duration(duration)} | {pct:.0f}% |"
                )
            lines.append("")

        # Bottlenecks
        if report.bottlenecks:
            lines.append("## Bottlenecks")
            lines.append("")
            for bottleneck in report.bottlenecks:
                lines.append(f"- {bottleneck}")
            lines.append("")

        # Recommendations
        if report.recommendations:
            lines.append("## Recommendations")
            lines.append("")
            for rec in report.recommendations:
                lines.append(f"- {rec}")
            lines.append("")

        # Task details
        if report.task_details:
            lines.append("## Task Details")
            lines.append("")
            lines.append("| Task | Duration | Status | Bottleneck Stage | Retries |")
            lines.append("|------|----------|--------|------------------|---------|")

            for task in report.task_details:
                task_id = task["task_id"]
                duration = task["duration"]
                status = task["status"]
                bottleneck = task["bottleneck_stage"] or "-"
                retries = task["retries"]

                # Add visual indicator for blocked tasks
                status_display = status
                if status == "blocked":
                    status_display = f"**{status}**"

                lines.append(
                    f"| {task_id} | {duration} | {status_display} | {bottleneck} | {retries} |"
                )
            lines.append("")

            # Show blocked reasons if any
            blocked_tasks = [t for t in report.task_details if t.get("blocked_reason")]
            if blocked_tasks:
                lines.append("### Blocked Task Details")
                lines.append("")
                for task in blocked_tasks:
                    lines.append(f"- **{task['task_id']}**: {task['blocked_reason']}")
                lines.append("")

        # Footer
        lines.append("---")
        lines.append("*Report generated by H-Claude Orchestrator*")

        return "\n".join(lines)

    def _format_json(self, report: ExecutionReport) -> str:
        """Format report as JSON.

        Args:
            report: ExecutionReport to format.

        Returns:
            JSON-formatted report string.
        """
        return json.dumps(report.to_dict(), indent=2)
