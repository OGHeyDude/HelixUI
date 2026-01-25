"""ADR-001 Diffusion Validation Gates for H-Claude Planning.

Implements the validation gates from the Diffusion Development Philosophy:
- SimulationValidator (Step 6): Phase Roadmap validation
- PhysicsValidator (Step 7): Task Plan scope/bloat validation
- ResolutionValidator (Step 8): Ticket determinism validation
- LookaheadValidator (Track B): Horizon check for future blocking

Each validator:
1. Loads the corresponding template from .claude/templates/template-prompts/think-tank/
2. Renders with context
3. Calls HC-Pro (port 2411) for LLM evaluation
4. Parses response for PASS/FAIL/WARN
5. Returns ValidationGateResult

ADR Reference: ADR-001-diffusion-development-framework.md
"""

import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import httpx
import yaml

from orchestrator.config import get_proxy_config

logger = logging.getLogger(__name__)


class ValidationStatus(Enum):
    """Result status for validation gates."""
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"


@dataclass
class ValidationFailure:
    """A single validation failure.

    Attributes:
        check: Which check failed (e.g., "traceability", "bloat_detection")
        location: Where in the document the issue was found
        issue: What is wrong
        fix: Suggested remediation
        severity: CRITICAL, HIGH, WARNING, INFO
    """
    check: str
    location: str
    issue: str
    fix: str
    severity: str = "CRITICAL"


@dataclass
class ValidationWarning:
    """A validation warning (non-blocking).

    Attributes:
        area: Which check produced the warning
        issue: What might be problematic
        affected_phases: List of phase IDs that might be affected
        mitigation: How to address if it becomes a problem
    """
    area: str
    issue: str
    affected_phases: list[str] = field(default_factory=list)
    mitigation: str = ""


@dataclass
class ValidationGateResult:
    """Result from a validation gate.

    Attributes:
        status: PASS, FAIL, or WARN
        validator_name: Which validator produced this result
        timestamp: When validation ran
        confidence: Confidence score (0.0-1.0) for PASS results
        failures: List of failures if FAIL
        warnings: List of warnings (even on PASS)
        summary: Human-readable summary
        raw_response: Raw LLM response for debugging
        latency_ms: Request time in milliseconds
        checks: Dict of check_name -> PASS/FAIL/WARN for individual checks
    """
    status: ValidationStatus
    validator_name: str
    timestamp: str
    confidence: float = 0.0
    failures: list[ValidationFailure] = field(default_factory=list)
    warnings: list[ValidationWarning] = field(default_factory=list)
    summary: str = ""
    raw_response: str = ""
    latency_ms: int = 0
    checks: dict[str, str] = field(default_factory=dict)


class DiffusionValidatorError(Exception):
    """Raised when a diffusion validator encounters an error."""
    pass


class DiffusionValidator(ABC):
    """Abstract base class for ADR-001 Diffusion Validation Gates."""

    # Template file name (relative to templates dir)
    TEMPLATE_NAME: str = ""
    # Default templates directory
    TEMPLATES_DIR = Path(".claude/templates/template-prompts/think-tank")

    def __init__(
        self,
        templates_dir: Optional[str] = None,
        timeout: float = 120.0,
    ):
        """Initialize the validator.

        Args:
            templates_dir: Override templates directory
            timeout: Request timeout in seconds
        """
        self.templates_dir = Path(templates_dir) if templates_dir else self.TEMPLATES_DIR
        self.timeout = timeout
        self._template: Optional[str] = None

    @property
    @abstractmethod
    def name(self) -> str:
        """Validator name for logging/results."""
        pass

    def load_template(self) -> str:
        """Load the validator template from disk.

        Returns:
            Template content as string

        Raises:
            DiffusionValidatorError: If template not found
        """
        if self._template is not None:
            return self._template

        template_path = self.templates_dir / self.TEMPLATE_NAME
        if not template_path.exists():
            raise DiffusionValidatorError(
                f"Template not found: {template_path}. "
                f"Expected at: {self.templates_dir / self.TEMPLATE_NAME}"
            )

        self._template = template_path.read_text()
        return self._template

    @abstractmethod
    def render_prompt(self, context: dict[str, Any]) -> str:
        """Render the template with context.

        Args:
            context: Context dict with template variables

        Returns:
            Rendered prompt string
        """
        pass

    def _call_llm(self, prompt: str) -> tuple[str, int]:
        """Call HC-Pro for validation.

        Args:
            prompt: The rendered prompt

        Returns:
            Tuple of (response_text, latency_ms)

        Raises:
            DiffusionValidatorError: On proxy errors
        """
        config = get_proxy_config("pro")

        payload = {
            "prompt": prompt,
            "workdir": "/tmp",
        }

        start = time.time()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    f"{config.base_url}/prompt",
                    json=payload,
                )
                latency_ms = int((time.time() - start) * 1000)

                if response.status_code != 200:
                    raise DiffusionValidatorError(
                        f"HC-Pro returned {response.status_code}: {response.text}"
                    )

                data = response.json()
                return data.get("response", ""), latency_ms

        except httpx.TimeoutException:
            raise DiffusionValidatorError(
                f"Validation request timed out after {self.timeout}s"
            )
        except httpx.ConnectError as e:
            raise DiffusionValidatorError(
                f"Failed to connect to HC-Pro: {e}"
            )

    def parse_response(self, response: str) -> ValidationGateResult:
        """Parse LLM response into ValidationGateResult.

        Handles both YAML and markdown formats.

        Args:
            response: Raw LLM response

        Returns:
            ValidationGateResult
        """
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        # Try to parse YAML (check for code block first)
        yaml_content = response
        if "```yaml" in response:
            match = re.search(r"```yaml\n(.*?)```", response, re.DOTALL)
            if match:
                yaml_content = match.group(1)

        try:
            data = yaml.safe_load(yaml_content)
            if isinstance(data, dict):
                return self._parse_yaml_result(data, response, timestamp)
        except yaml.YAMLError:
            pass

        # Fallback: Parse from text patterns
        return self._parse_text_result(response, timestamp)

    def _parse_yaml_result(
        self,
        data: dict,
        raw: str,
        timestamp: str
    ) -> ValidationGateResult:
        """Parse YAML-formatted result.

        Args:
            data: Parsed YAML dict
            raw: Raw response for storage
            timestamp: Validation timestamp

        Returns:
            ValidationGateResult
        """
        # Determine status
        status_str = data.get("result") or data.get("validation", {}).get("result") or data.get("status", "")
        status_str = str(status_str).upper()

        if status_str == "PASS":
            status = ValidationStatus.PASS
        elif status_str == "WARN":
            status = ValidationStatus.WARN
        else:
            status = ValidationStatus.FAIL

        # Extract confidence
        confidence = data.get("confidence", 0.0)
        if isinstance(confidence, str):
            try:
                confidence = float(confidence)
            except ValueError:
                confidence = 0.0

        # Extract failures
        failures = []
        for f in data.get("failures", []):
            if isinstance(f, dict):
                failures.append(ValidationFailure(
                    check=f.get("check") or f.get("type", "unknown"),
                    location=f.get("location", ""),
                    issue=f.get("issue", ""),
                    fix=f.get("fix") or f.get("recommendation", ""),
                    severity=f.get("severity", "CRITICAL"),
                ))

        # Extract warnings
        warnings = []
        for w in data.get("warnings", []):
            if isinstance(w, dict):
                warnings.append(ValidationWarning(
                    area=w.get("area") or w.get("type", "unknown"),
                    issue=w.get("issue") or w.get("message", ""),
                    affected_phases=w.get("affected_phases", []),
                    mitigation=w.get("mitigation", ""),
                ))

        # Extract checks dict
        checks = data.get("checks", {})
        if isinstance(checks, dict):
            checks = {k: str(v) for k, v in checks.items()}
        else:
            checks = {}

        # Extract summary
        summary = data.get("summary") or data.get("approval") or data.get("notes", "")
        if isinstance(summary, list):
            summary = "\n".join(str(s) for s in summary)

        return ValidationGateResult(
            status=status,
            validator_name=self.name,
            timestamp=timestamp,
            confidence=confidence,
            failures=failures,
            warnings=warnings,
            summary=str(summary),
            raw_response=raw,
            checks=checks,
        )

    def _parse_text_result(self, response: str, timestamp: str) -> ValidationGateResult:
        """Parse text-formatted result (fallback).

        Args:
            response: Raw response text
            timestamp: Validation timestamp

        Returns:
            ValidationGateResult
        """
        response_upper = response.upper()

        # Determine status from keywords
        if "RESULT: PASS" in response_upper or "STATUS: PASS" in response_upper:
            status = ValidationStatus.PASS
        elif "RESULT: WARN" in response_upper or "STATUS: WARN" in response_upper:
            status = ValidationStatus.WARN
        elif "RESULT: FAIL" in response_upper or "STATUS: FAIL" in response_upper:
            status = ValidationStatus.FAIL
        elif "VALIDATION: PASS" in response_upper:
            status = ValidationStatus.PASS
        elif "VALIDATION: FAIL" in response_upper:
            status = ValidationStatus.FAIL
        else:
            # Default to FAIL if we can't determine
            status = ValidationStatus.FAIL

        return ValidationGateResult(
            status=status,
            validator_name=self.name,
            timestamp=timestamp,
            summary=response[:500],  # First 500 chars as summary
            raw_response=response,
        )

    @abstractmethod
    def validate(self, context: dict[str, Any]) -> ValidationGateResult:
        """Run the validation.

        Args:
            context: Validation context with required data

        Returns:
            ValidationGateResult
        """
        pass


class SimulationValidator(DiffusionValidator):
    """Step 6 Gate: Phase Roadmap validation.

    Validates that the Phase Roadmap maintains alignment between
    Vision (NORTHSTAR) and Reality (codebase constraints).

    Questions answered:
    - Does each task trace to a NORTHSTAR goal?
    - Are bedrock references (files/constraints) accurate?
    - Is the scope appropriate (3-7 tasks)?
    """

    TEMPLATE_NAME = "validator_simulation.md"

    @property
    def name(self) -> str:
        return "simulation"

    def render_prompt(self, context: dict[str, Any]) -> str:
        """Render simulation validation prompt.

        Required context:
            phase_roadmap: Phase roadmap content (YAML or dict)
            northstar_content: NORTHSTAR.md content
            roadmap_content: ROADMAP.yaml content

        Optional context:
            session_path: Path to think-tank session
            research_context: Additional research content
        """
        template = self.load_template()

        # Build prompt with context
        phase_roadmap = context.get("phase_roadmap", "")
        if isinstance(phase_roadmap, dict):
            phase_roadmap = yaml.dump(phase_roadmap, default_flow_style=False)

        prompt = f"""You are a Simulation Validator for the Diffusion Development process.

## Your Task

Validate the following Phase Roadmap against NORTHSTAR and codebase reality.

## Phase Roadmap to Validate

```yaml
{phase_roadmap}
```

## NORTHSTAR (Vision)

{context.get('northstar_content', '(not provided)')}

## ROADMAP (Strategy)

{context.get('roadmap_content', '(not provided)')}

## Validation Instructions

{template}

## Output

Produce a YAML response with your validation result.
"""
        return prompt

    def validate(self, context: dict[str, Any]) -> ValidationGateResult:
        """Run simulation validation.

        Args:
            context: Must include phase_roadmap, northstar_content, roadmap_content

        Returns:
            ValidationGateResult
        """
        prompt = self.render_prompt(context)
        response, latency_ms = self._call_llm(prompt)
        result = self.parse_response(response)
        result.latency_ms = latency_ms
        return result


class PhysicsValidator(DiffusionValidator):
    """Step 7 Gate: Task Plan scope and bloat validation.

    Ensures the Task Plan stays within scope - no bloat, no drift,
    no over-engineering.

    Questions answered:
    - Does every task have valid traceability?
    - Is there any bloat (orphan tasks, unauthorized features)?
    - Do dependencies form a valid DAG?
    - Is coverage adequate (>=90%)?
    """

    TEMPLATE_NAME = "validator_physics.md"

    @property
    def name(self) -> str:
        return "physics"

    def render_prompt(self, context: dict[str, Any]) -> str:
        """Render physics validation prompt.

        Required context:
            task_plan: Task plan content (queue.json tasks or dict)
            phase_roadmap: Phase roadmap for traceability checking

        Optional context:
            strategic_brief: Strategic brief for additional context
        """
        template = self.load_template()

        task_plan = context.get("task_plan", [])
        if isinstance(task_plan, list):
            task_plan = yaml.dump({"tasks": task_plan}, default_flow_style=False)
        elif isinstance(task_plan, dict):
            task_plan = yaml.dump(task_plan, default_flow_style=False)

        phase_roadmap = context.get("phase_roadmap", "")
        if isinstance(phase_roadmap, dict):
            phase_roadmap = yaml.dump(phase_roadmap, default_flow_style=False)

        prompt = f"""You are a Physics Validator for the Diffusion Development process.

## Your Task

Validate the Task Plan for scope compliance and bloat detection.

## Task Plan to Validate

```yaml
{task_plan}
```

## Phase Roadmap (Approved Scope)

```yaml
{phase_roadmap}
```

## Strategic Brief

{context.get('strategic_brief', '(not provided)')}

## Validation Instructions

{template}

## Output

Produce a YAML response with your validation result.
"""
        return prompt

    def validate(self, context: dict[str, Any]) -> ValidationGateResult:
        """Run physics validation.

        Args:
            context: Must include task_plan, phase_roadmap

        Returns:
            ValidationGateResult
        """
        prompt = self.render_prompt(context)
        response, latency_ms = self._call_llm(prompt)
        result = self.parse_response(response)
        result.latency_ms = latency_ms
        return result


class ResolutionValidator(DiffusionValidator):
    """Step 8 Gate: Ticket determinism validation.

    Validates Sub-Task Tickets before worker execution. Ensures each
    ticket is deterministic and provides complete bedrock context.

    Questions answered:
    - Can a worker execute this ticket without guessing?
    - Is the context complete (goal, bedrock, instruction)?
    - Is the scope appropriate (MAX 3 files, MAX 150 lines)?
    - Are acceptance criteria testable?
    """

    TEMPLATE_NAME = "validator_resolution.md"

    @property
    def name(self) -> str:
        return "resolution"

    def render_prompt(self, context: dict[str, Any]) -> str:
        """Render resolution validation prompt.

        Required context:
            tickets: List of ticket dicts or YAML content

        Optional context:
            task_plan: Task plan for traceability
        """
        template = self.load_template()

        tickets = context.get("tickets", [])
        if isinstance(tickets, list):
            tickets = yaml.dump({"tickets": tickets}, default_flow_style=False)
        elif isinstance(tickets, dict):
            tickets = yaml.dump(tickets, default_flow_style=False)

        prompt = f"""You are a Resolution Validator for the Diffusion Development process.

## Your Task

Validate the following tickets for determinism and completeness.

## Tickets to Validate

```yaml
{tickets}
```

## Validation Instructions

{template}

## Output

Produce a YAML response with your validation result.
"""
        return prompt

    def validate(self, context: dict[str, Any]) -> ValidationGateResult:
        """Run resolution validation.

        Args:
            context: Must include tickets

        Returns:
            ValidationGateResult
        """
        prompt = self.render_prompt(context)
        response, latency_ms = self._call_llm(prompt)
        result = self.parse_response(response)
        result.latency_ms = latency_ms
        return result


class LookaheadValidator(DiffusionValidator):
    """Track B Gate: Horizon check for future blocking.

    Runs parallel to Track A validators. Ensures current implementation
    doesn't block the future User Experience defined in NORTHSTAR.

    Questions answered:
    - Does this code block the future?
    - Is the implementation compatible with NORTHSTAR vision?
    - Does this create unacceptable technical debt?
    - Will this integrate with upcoming phases?
    """

    TEMPLATE_NAME = "validator_lookahead.md"

    @property
    def name(self) -> str:
        return "lookahead"

    def render_prompt(self, context: dict[str, Any]) -> str:
        """Render lookahead validation prompt.

        Required context:
            completed_ticket: The completed ticket/task details
            northstar_content: NORTHSTAR.md content

        Optional context:
            roadmap_content: ROADMAP.yaml for future phase analysis
            code_changes: Summary of code changes made
        """
        template = self.load_template()

        completed_ticket = context.get("completed_ticket", {})
        if isinstance(completed_ticket, dict):
            completed_ticket = yaml.dump(completed_ticket, default_flow_style=False)

        prompt = f"""You are a Lookahead Validator for the Diffusion Development process.

## Your Task

Validate that the completed work doesn't block future NORTHSTAR requirements.

## Completed Ticket

```yaml
{completed_ticket}
```

## Code Changes Summary

{context.get('code_changes', '(not provided)')}

## NORTHSTAR (Vision/Future)

{context.get('northstar_content', '(not provided)')}

## ROADMAP (Future Phases)

{context.get('roadmap_content', '(not provided)')}

## Validation Instructions

{template}

## Output

Produce a YAML response with your validation result.
Important: This is a non-blocking check. WARN results should document concerns but allow proceed.
"""
        return prompt

    def validate(self, context: dict[str, Any]) -> ValidationGateResult:
        """Run lookahead validation.

        Args:
            context: Must include completed_ticket, northstar_content

        Returns:
            ValidationGateResult
        """
        prompt = self.render_prompt(context)
        response, latency_ms = self._call_llm(prompt)
        result = self.parse_response(response)
        result.latency_ms = latency_ms
        return result


# =============================================================================
# Convenience Functions
# =============================================================================


def run_simulation_validation(
    phase_roadmap: dict | str,
    northstar_path: str,
    roadmap_path: str,
    templates_dir: Optional[str] = None,
) -> ValidationGateResult:
    """Convenience function to run simulation validation.

    Args:
        phase_roadmap: Phase roadmap content
        northstar_path: Path to NORTHSTAR.md
        roadmap_path: Path to ROADMAP.yaml
        templates_dir: Optional templates directory override

    Returns:
        ValidationGateResult
    """
    validator = SimulationValidator(templates_dir=templates_dir)

    northstar_content = Path(northstar_path).read_text() if Path(northstar_path).exists() else ""
    roadmap_content = Path(roadmap_path).read_text() if Path(roadmap_path).exists() else ""

    return validator.validate({
        "phase_roadmap": phase_roadmap,
        "northstar_content": northstar_content,
        "roadmap_content": roadmap_content,
    })


def run_physics_validation(
    task_plan: list | dict | str,
    phase_roadmap: dict | str,
    strategic_brief: Optional[dict] = None,
    templates_dir: Optional[str] = None,
) -> ValidationGateResult:
    """Convenience function to run physics validation.

    Args:
        task_plan: Task plan (queue.json tasks)
        phase_roadmap: Phase roadmap content
        strategic_brief: Optional strategic brief
        templates_dir: Optional templates directory override

    Returns:
        ValidationGateResult
    """
    validator = PhysicsValidator(templates_dir=templates_dir)

    brief_str = ""
    if strategic_brief:
        brief_str = yaml.dump(strategic_brief, default_flow_style=False)

    return validator.validate({
        "task_plan": task_plan,
        "phase_roadmap": phase_roadmap,
        "strategic_brief": brief_str,
    })


def run_resolution_validation(
    tickets: list | dict | str,
    templates_dir: Optional[str] = None,
) -> ValidationGateResult:
    """Convenience function to run resolution validation.

    Args:
        tickets: Tickets to validate
        templates_dir: Optional templates directory override

    Returns:
        ValidationGateResult
    """
    validator = ResolutionValidator(templates_dir=templates_dir)

    return validator.validate({
        "tickets": tickets,
    })


def run_lookahead_validation(
    completed_ticket: dict | str,
    northstar_path: str,
    roadmap_path: Optional[str] = None,
    code_changes: Optional[str] = None,
    templates_dir: Optional[str] = None,
) -> ValidationGateResult:
    """Convenience function to run lookahead validation.

    Args:
        completed_ticket: Completed ticket details
        northstar_path: Path to NORTHSTAR.md
        roadmap_path: Optional path to ROADMAP.yaml
        code_changes: Optional summary of code changes
        templates_dir: Optional templates directory override

    Returns:
        ValidationGateResult
    """
    validator = LookaheadValidator(templates_dir=templates_dir)

    northstar_content = Path(northstar_path).read_text() if Path(northstar_path).exists() else ""
    roadmap_content = ""
    if roadmap_path and Path(roadmap_path).exists():
        roadmap_content = Path(roadmap_path).read_text()

    return validator.validate({
        "completed_ticket": completed_ticket,
        "northstar_content": northstar_content,
        "roadmap_content": roadmap_content,
        "code_changes": code_changes or "",
    })


def format_validation_report(result: ValidationGateResult) -> str:
    """Format a ValidationGateResult as a human-readable report.

    Args:
        result: The validation result

    Returns:
        Formatted markdown report
    """
    lines = [
        f"# {result.validator_name.title()} Validation Report",
        "",
        f"**Status:** {result.status.value}",
        f"**Timestamp:** {result.timestamp}",
        f"**Latency:** {result.latency_ms}ms",
    ]

    if result.confidence > 0:
        lines.append(f"**Confidence:** {result.confidence:.2f}")

    if result.summary:
        lines.extend(["", "## Summary", "", result.summary])

    if result.checks:
        lines.extend(["", "## Checks"])
        for check, status in result.checks.items():
            lines.append(f"- **{check}:** {status}")

    if result.failures:
        lines.extend(["", "## Failures"])
        for i, f in enumerate(result.failures, 1):
            lines.extend([
                f"",
                f"### {i}. {f.check}",
                f"- **Location:** {f.location}",
                f"- **Issue:** {f.issue}",
                f"- **Fix:** {f.fix}",
                f"- **Severity:** {f.severity}",
            ])

    if result.warnings:
        lines.extend(["", "## Warnings"])
        for w in result.warnings:
            lines.extend([
                f"",
                f"- **{w.area}:** {w.issue}",
            ])
            if w.affected_phases:
                lines.append(f"  - Affected: {', '.join(w.affected_phases)}")
            if w.mitigation:
                lines.append(f"  - Mitigation: {w.mitigation}")

    return "\n".join(lines)
