"""RetrospectiveAgent - Analyze completed phases using HC-Opus.

Per ADR-023: Single Opus agent that analyzes execution patterns and proposes
improvements. Triggers on failure rate >10%, circuit breaker trip, or near-miss.
"""

import json
import logging
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# HC-Opus proxy configuration
HC_OPUS_URL = "http://localhost:2410"
HC_OPUS_TIMEOUT = 120  # seconds


@dataclass
class Pattern:
    """Detected pattern from metrics analysis."""
    id: str
    type: str  # recurring_error, near_miss, performance_degradation
    error_signature: Optional[str] = None
    occurrences: int = 0
    affected_tasks: list[str] = field(default_factory=list)
    confidence: float = 0.0
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    context: Optional[str] = None


@dataclass
class Recommendation:
    """Recommendation from Retrospective analysis."""
    id: str
    pattern_id: str
    layer: int  # 1 = auto, 2 = probationary, 3 = manual
    category: str  # threshold, routing, investigation, workflow, prompt
    action: str  # adjust_parameter, investigate, modify_workflow
    target: str  # Parameter or component name
    current_value: Optional[Any] = None
    proposed_value: Optional[Any] = None
    bounds: Optional[list[float]] = None
    rationale: str = ""
    expected_impact: str = ""
    rollback_trigger: Optional[str] = None
    confidence: str = "medium"  # high, medium, low
    evidence: list[str] = field(default_factory=list)
    suggested_steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "id": self.id,
            "pattern_id": self.pattern_id,
            "layer": self.layer,
            "category": self.category,
            "action": self.action,
            "target": self.target,
            "current_value": self.current_value,
            "proposed_value": self.proposed_value,
            "bounds": self.bounds,
            "rationale": self.rationale,
            "expected_impact": self.expected_impact,
            "rollback_trigger": self.rollback_trigger,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "suggested_steps": self.suggested_steps,
        }


@dataclass
class LearningReport:
    """Output of Retrospective analysis."""
    timestamp: datetime
    session_id: str
    tasks_analyzed: int
    trigger: str  # failure_rate, circuit_breaker, near_miss, manual
    patterns: list[Pattern] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)
    outcome_verification: list[dict[str, Any]] = field(default_factory=list)
    raw_analysis: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for YAML serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "session_id": self.session_id,
            "tasks_analyzed": self.tasks_analyzed,
            "trigger": self.trigger,
            "patterns": [
                {
                    "id": p.id,
                    "type": p.type,
                    "error_signature": p.error_signature,
                    "occurrences": p.occurrences,
                    "affected_tasks": p.affected_tasks,
                    "confidence": p.confidence,
                    "first_seen": p.first_seen.isoformat() if p.first_seen else None,
                    "last_seen": p.last_seen.isoformat() if p.last_seen else None,
                    "context": p.context,
                }
                for p in self.patterns
            ],
            "recommendations": [r.to_dict() for r in self.recommendations],
            "outcome_verification": self.outcome_verification,
        }


class RetrospectiveAgent:
    """Retrospective agent for pattern identification using HC-Opus.

    Per ADR-023:
    - Uses HC-Opus (port 2410) for deep analysis
    - Analyzes metrics.json for patterns
    - Triggers on: failure rate >10%, circuit breaker, near-miss, manual
    - Produces structured LearningReport with patterns and recommendations
    """

    FAILURE_RATE_THRESHOLD = 0.10  # 10%

    def __init__(
        self,
        metrics_path: str = ".claude/metrics.json",
        learning_yaml_path: str = ".claude/learning.yaml",
        journal_path: str = ".claude/learning_journal.yaml",
        use_opus: bool = True,
    ):
        self.metrics_path = Path(metrics_path)
        self.learning_yaml_path = Path(learning_yaml_path)
        self.journal_path = Path(journal_path)
        self.use_opus = use_opus

    def should_trigger(
        self,
        failure_rate: Optional[float] = None,
        circuit_breaker_tripped: bool = False,
        near_misses: Optional[list[dict]] = None,
    ) -> tuple[bool, str]:
        """Check if Retrospective should trigger.

        Args:
            failure_rate: Current failure rate (0.0 to 1.0)
            circuit_breaker_tripped: Whether circuit breaker triggered
            near_misses: List of near-miss events

        Returns:
            Tuple of (should_trigger, trigger_reason)
        """
        if circuit_breaker_tripped:
            return True, "circuit_breaker"

        if failure_rate is not None and failure_rate > self.FAILURE_RATE_THRESHOLD:
            return True, "failure_rate"

        if near_misses and len(near_misses) >= 3:
            return True, "near_miss"

        # Check for very high utilization near-misses (>95%)
        if near_misses:
            for nm in near_misses:
                if nm.get("utilization", 0) > 0.95:
                    return True, "near_miss"

        return False, ""

    def analyze(
        self,
        trigger: str = "manual",
        pending_verification: Optional[list[dict]] = None,
    ) -> LearningReport:
        """Analyze metrics and produce learning report.

        Args:
            trigger: What triggered this analysis
            pending_verification: Previous changes to verify outcomes

        Returns:
            LearningReport with patterns and recommendations
        """
        session_id = f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        # Load metrics data
        metrics_data = self._load_metrics()

        # Analyze patterns
        patterns = self._analyze_patterns(metrics_data)

        # Generate recommendations
        recommendations = []

        if self.use_opus:
            # Use HC-Opus for deep analysis
            opus_result = self._call_opus(metrics_data, patterns, pending_verification)
            if opus_result:
                recommendations = opus_result.get("recommendations", [])
                outcome_verification = opus_result.get("outcome_verification", [])
            else:
                # Fallback to rule-based recommendations
                recommendations = self._generate_rule_based_recommendations(patterns)
                outcome_verification = []
        else:
            # Rule-based only
            recommendations = self._generate_rule_based_recommendations(patterns)
            outcome_verification = []

        return LearningReport(
            timestamp=datetime.now(),
            session_id=session_id,
            tasks_analyzed=len(metrics_data.get("completed_tasks", [])) + len(metrics_data.get("reality_metrics", [])),
            trigger=trigger,
            patterns=patterns,
            recommendations=recommendations,
            outcome_verification=outcome_verification,
        )

    def analyze_phases(self, phases: list[dict]) -> list[str]:
        """Legacy method: Analyze a list of phases for patterns and trends.

        Maintained for backward compatibility.

        Args:
            phases: List of phase dictionaries

        Returns:
            List of pattern descriptions (strings)
        """
        if not isinstance(phases, list):
            raise ValueError("Input must be a list of phases")

        if not phases:
            return []

        patterns = []
        patterns.extend(self._analyze_durations(phases))
        patterns.extend(self._analyze_errors(phases))
        patterns.extend(self._analyze_retries(phases))
        return patterns

    def _load_metrics(self) -> dict[str, Any]:
        """Load metrics data from file."""
        if not self.metrics_path.exists():
            logger.warning(f"Metrics file not found: {self.metrics_path}")
            return {"completed_tasks": [], "reality_metrics": []}

        try:
            return json.loads(self.metrics_path.read_text())
        except (json.JSONDecodeError, IOError) as e:
            logger.error(f"Failed to load metrics: {e}")
            return {"completed_tasks": [], "reality_metrics": []}

    def _analyze_patterns(self, metrics_data: dict[str, Any]) -> list[Pattern]:
        """Extract patterns from metrics data."""
        patterns = []
        pattern_id = 0

        # Analyze completed tasks for error patterns
        completed = metrics_data.get("completed_tasks", [])
        failed_tasks = [t for t in completed if t.get("final_status") == "blocked"]

        if failed_tasks:
            # Group by error type
            error_groups: dict[str, list[dict]] = {}
            for task in failed_tasks:
                error_type = task.get("error", task.get("blocked_stage", "unknown_error"))
                if error_type not in error_groups:
                    error_groups[error_type] = []
                error_groups[error_type].append(task)

            # Create patterns for recurring errors
            for error_type, tasks in error_groups.items():
                if len(tasks) >= 2:  # At least 2 occurrences
                    pattern_id += 1
                    pattern = Pattern(
                        id=f"PAT-{pattern_id:03d}",
                        type="recurring_error",
                        error_signature=error_type,
                        occurrences=len(tasks),
                        affected_tasks=[t.get("task_id", "") for t in tasks],
                        confidence=min(0.5 + (len(tasks) * 0.1), 0.99),
                        first_seen=datetime.now(),
                        last_seen=datetime.now(),
                        context=f"Error '{error_type}' occurred {len(tasks)} times",
                    )
                    patterns.append(pattern)

        # Analyze reality metrics for BLOCK verdicts
        reality = metrics_data.get("reality_metrics", [])
        block_count = sum(1 for r in reality if r.get("verdict") == "BLOCK")
        if block_count >= 3:
            pattern_id += 1
            patterns.append(Pattern(
                id=f"PAT-{pattern_id:03d}",
                type="recurring_error",
                error_signature="reality_check_block",
                occurrences=block_count,
                affected_tasks=[r.get("task_id", "") for r in reality if r.get("verdict") == "BLOCK"],
                confidence=0.8,
                context=f"Reality check blocked {block_count} tasks",
            ))

        return patterns

    def _generate_rule_based_recommendations(
        self,
        patterns: list[Pattern],
    ) -> list[Recommendation]:
        """Generate recommendations based on detected patterns."""
        recommendations = []
        rec_id = 0

        for pattern in patterns:
            rec_id += 1

            if "timeout" in (pattern.error_signature or "").lower():
                # Timeout errors -> suggest increasing timeout
                recommendations.append(Recommendation(
                    id=f"REC-{rec_id:03d}",
                    pattern_id=pattern.id,
                    layer=1,  # Auto-apply
                    category="threshold",
                    action="adjust_parameter",
                    target="timeout_flash",
                    current_value=30,
                    proposed_value=60,
                    bounds=[30, 120],
                    rationale=f"{pattern.occurrences} timeouts suggest threshold too aggressive",
                    expected_impact="Reduce timeout failures by ~50-80%",
                    rollback_trigger="success_rate < 0.7",
                    confidence="medium",
                    evidence=pattern.affected_tasks[:5],
                ))
            elif "retry" in (pattern.error_signature or "").lower():
                # Retry exhaustion -> suggest increasing retry count
                rec_id += 1
                recommendations.append(Recommendation(
                    id=f"REC-{rec_id:03d}",
                    pattern_id=pattern.id,
                    layer=1,
                    category="threshold",
                    action="adjust_parameter",
                    target="retry_count",
                    current_value=5,
                    proposed_value=7,
                    bounds=[3, 10],
                    rationale=f"Retry exhaustion in {pattern.occurrences} tasks",
                    expected_impact="Allow more recovery attempts",
                    rollback_trigger="success_rate < 0.7",
                    confidence="medium",
                    evidence=pattern.affected_tasks[:5],
                ))
            else:
                # Unknown error -> suggest investigation (Layer 3)
                rec_id += 1
                recommendations.append(Recommendation(
                    id=f"REC-{rec_id:03d}",
                    pattern_id=pattern.id,
                    layer=3,  # Manual
                    category="investigation",
                    action="investigate",
                    target=pattern.error_signature or "unknown_error",
                    rationale=f"Recurring error pattern: {pattern.error_signature}",
                    expected_impact="Root cause analysis needed",
                    confidence="low",
                    evidence=pattern.affected_tasks[:5],
                    suggested_steps=[
                        f"Review error logs for {pattern.error_signature}",
                        "Check if infrastructure issue",
                        "Verify proxy health",
                    ],
                ))

        return recommendations

    def _call_opus(
        self,
        metrics_data: dict[str, Any],
        patterns: list[Pattern],
        pending_verification: Optional[list[dict]],
    ) -> Optional[dict[str, Any]]:
        """Call HC-Opus for deep analysis.

        Returns:
            Dict with 'recommendations' and 'outcome_verification' keys,
            or None if call fails.
        """
        # Build the prompt for Opus
        prompt = self._build_opus_prompt(metrics_data, patterns, pending_verification)

        try:
            # Call HC-Opus via spawn command
            # Per CLAUDE.md: Use ANTHROPIC_BASE_URL for HC-Opus
            result = subprocess.run(
                [
                    "bash", "-c",
                    f'ANTHROPIC_BASE_URL={HC_OPUS_URL} claude --dangerously-skip-permissions -p "{prompt}" --output-format json 2>/dev/null'
                ],
                capture_output=True,
                text=True,
                timeout=HC_OPUS_TIMEOUT,
                cwd=str(Path.cwd()),
            )

            if result.returncode != 0:
                logger.warning(f"HC-Opus call failed: {result.stderr}")
                return None

            # Parse response
            return self._parse_opus_response(result.stdout)

        except subprocess.TimeoutExpired:
            logger.warning("HC-Opus call timed out")
            return None
        except Exception as e:
            logger.error(f"HC-Opus call error: {e}")
            return None

    def _build_opus_prompt(
        self,
        metrics_data: dict[str, Any],
        patterns: list[Pattern],
        pending_verification: Optional[list[dict]],
    ) -> str:
        """Build the analysis prompt for HC-Opus."""
        patterns_text = "\n".join([
            f"- {p.id}: {p.type} - {p.error_signature} ({p.occurrences} occurrences)"
            for p in patterns
        ]) if patterns else "No patterns detected"

        verification_text = ""
        if pending_verification:
            verification_text = """
MANDATORY: Before analyzing new patterns, evaluate these previous changes:
""" + "\n".join([
                f"- {v.get('change_id')}: {v.get('parameter')} changed from {v.get('old_value')} to {v.get('new_value')}"
                for v in pending_verification
            ])

        # Limit metrics to avoid token overflow
        completed = metrics_data.get("completed_tasks", [])[-20:]  # Last 20 tasks

        prompt = f"""Analyze this execution data and provide structured recommendations.

DETECTED PATTERNS:
{patterns_text}

RECENT TASK METRICS (last 20):
{json.dumps(completed, indent=2)[:3000]}

{verification_text}

OUTPUT FORMAT (JSON):
{{
  "outcome_verification": [
    {{"change_id": "CHG-001", "verdict": "improved|no_effect|degraded", "evidence": "..."}}
  ],
  "recommendations": [
    {{
      "id": "REC-001",
      "pattern_id": "PAT-001",
      "layer": 1,
      "category": "threshold",
      "action": "adjust_parameter",
      "target": "timeout_flash",
      "current_value": 30,
      "proposed_value": 60,
      "bounds": [30, 120],
      "rationale": "...",
      "expected_impact": "...",
      "rollback_trigger": "success_rate < 0.7",
      "confidence": "high|medium|low",
      "evidence": ["TASK-001", "TASK-002"]
    }}
  ]
}}

GOVERNANCE LAYERS:
- Layer 1 (auto): Thresholds within bounds
- Layer 2 (probationary): Routing, priorities
- Layer 3 (manual ADR): Prompts, workflow changes

Respond ONLY with the JSON object, no explanation."""

        # Escape quotes for shell
        return prompt.replace('"', '\\"').replace("'", "\\'")

    def _parse_opus_response(self, response: str) -> Optional[dict[str, Any]]:
        """Parse the JSON response from HC-Opus."""
        try:
            # Try to extract JSON from response
            # Sometimes the response may have markdown wrapping
            if "```json" in response:
                start = response.find("```json") + 7
                end = response.find("```", start)
                response = response[start:end].strip()
            elif "```" in response:
                start = response.find("```") + 3
                end = response.find("```", start)
                response = response[start:end].strip()

            data = json.loads(response)

            # Convert raw recommendations to Recommendation objects
            recommendations = []
            for rec_data in data.get("recommendations", []):
                recommendations.append(Recommendation(
                    id=rec_data.get("id", f"REC-{len(recommendations)+1:03d}"),
                    pattern_id=rec_data.get("pattern_id", "UNKNOWN"),
                    layer=rec_data.get("layer", 3),
                    category=rec_data.get("category", "investigation"),
                    action=rec_data.get("action", "investigate"),
                    target=rec_data.get("target", "unknown"),
                    current_value=rec_data.get("current_value"),
                    proposed_value=rec_data.get("proposed_value"),
                    bounds=rec_data.get("bounds"),
                    rationale=rec_data.get("rationale", ""),
                    expected_impact=rec_data.get("expected_impact", ""),
                    rollback_trigger=rec_data.get("rollback_trigger"),
                    confidence=rec_data.get("confidence", "medium"),
                    evidence=rec_data.get("evidence", []),
                    suggested_steps=rec_data.get("suggested_steps", []),
                ))

            return {
                "recommendations": recommendations,
                "outcome_verification": data.get("outcome_verification", []),
            }

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse Opus response as JSON: {e}")
            return None

    # Legacy analysis methods for backward compatibility
    def _analyze_durations(self, phases: list[dict]) -> list[str]:
        """Extract patterns and trends related to phase durations."""
        durations = [p["duration"] for p in phases if "duration" in p]
        if not durations:
            return []

        avg = sum(durations) / len(durations)
        patterns = [f"Average duration established: {avg}"]

        if len(durations) > 1 and all(d1 > d2 for d1, d2 in zip(durations, durations[1:])):
            patterns.append("Trend: duration improvement identified (decreasing)")

        return patterns

    def _analyze_errors(self, phases: list[dict]) -> list[str]:
        """Extract patterns related to recurring errors and failure rates."""
        errors = [p["error"] for p in phases if p.get("status") == "failed" and "error" in p]
        if not errors:
            return []

        counts = Counter(errors)
        patterns = []
        for error in sorted(counts):
            patterns.append(f"Recurring pattern identified for error: {error}")
            if counts[error] > 1:
                patterns.append(f"High error frequency detected for: {error}")

        return patterns

    def _analyze_retries(self, phases: list[dict]) -> list[str]:
        """Extract patterns related to near-misses (high retry counts)."""
        patterns = []
        for phase in phases:
            retries = phase.get("retries", 0)
            if retries > 0:
                name = phase.get("name", "unknown")
                patterns.append(
                    f"Near-miss detected in phase {name}: {retries} retries required to complete"
                )
        return patterns
