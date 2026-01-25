"""Strategist agent invocation for H-Claude planning.

The Strategist (Pro model) is responsible for:
- Validation: Check alignment with NORTHSTAR
- Risk assessment: Identify potential issues
- Decision classification: Technical (auto) vs User-facing (block)
- Memory check: Search HC-LOG for past failures (ADR-021)

Output: STRATEGIC_BRIEF.yaml (GO) or BLOCKER_REPORT.md (BLOCKED)
"""

import logging
import os
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

import httpx
import yaml

from orchestrator.config import get_proxy_config

logger = logging.getLogger(__name__)

# Import prompt size limits from shared constants (prevent circular imports)
from orchestrator.planning.constants import (
    MAX_PROMPT_SIZE,
    PROMPT_SIZE_WARNING_THRESHOLD,
    load_skeleton,
)


# Module-level cache for tech profile
_tech_profile_cache: dict[str, "TechProfile"] = {}


@dataclass
class TechProfile:
    """Tech preferences profile loaded from TECH_PROFILE.yaml.

    Provides project-wide technical preferences for planning decisions.
    """

    version: int
    languages: dict
    frameworks: dict
    testing: dict
    style: dict
    patterns: dict
    conventions: dict = field(default_factory=dict)
    dependencies: dict = field(default_factory=dict)
    protected_paths: list[str] = field(default_factory=list)
    planning_hints: list[str] = field(default_factory=list)
    raw_content: str = ""

    @classmethod
    def from_yaml(cls, content: str) -> "TechProfile":
        """Parse TechProfile from YAML content.

        Args:
            content: Raw YAML string

        Returns:
            TechProfile instance
        """
        data = yaml.safe_load(content)
        if not data:
            raise ValueError("Empty TECH_PROFILE.yaml")

        return cls(
            version=data.get("version", 1),
            languages=data.get("languages", {}),
            frameworks=data.get("frameworks", {}),
            testing=data.get("testing", {}),
            style=data.get("style", {}),
            patterns=data.get("patterns", {}),
            conventions=data.get("conventions", {}),
            dependencies=data.get("dependencies", {}),
            protected_paths=data.get("protected_paths", []),
            planning_hints=data.get("planning_hints", []),
            raw_content=content,
        )

    def to_context_string(self) -> str:
        """Format tech profile for inclusion in prompts.

        Returns:
            Formatted string for prompt context
        """
        lines = [
            "## Tech Profile",
            "",
            f"**Primary Language:** {self.languages.get('primary', 'not specified')}",
            f"**Backend Framework:** {self.frameworks.get('backend', 'not specified')}",
            f"**Frontend Framework:** {self.frameworks.get('frontend', 'not specified')}",
            f"**Testing:** {self.testing.get('unit', 'not specified')} (unit), {self.testing.get('e2e', 'not specified')} (e2e)",
            f"**Style:** {self.style.get('formatter', 'not specified')} (formatter), {self.style.get('linter', 'not specified')} (linter)",
            "",
            "**Patterns:**",
            f"- Error handling: {self.patterns.get('error_handling', 'not specified')}",
            f"- Logging: {self.patterns.get('logging', 'not specified')}",
            f"- Async: {self.patterns.get('async_pattern', 'not specified')}",
        ]

        if self.protected_paths:
            lines.extend(["", "**Protected Paths (avoid modifying):**"])
            for path in self.protected_paths:
                lines.append(f"- {path}")

        if self.planning_hints:
            lines.extend(["", "**Planning Hints:**"])
            for hint in self.planning_hints:
                lines.append(f"- {hint}")

        return "\n".join(lines)


def load_tech_profile(
    profile_path: Optional[str] = None,
    ssot_path: Optional[str] = None,
    use_cache: bool = True,
) -> Optional[TechProfile]:
    """Load tech profile from TECH_PROFILE.yaml.

    Attempts to load from explicit path, then SSoT path, then common locations.
    Profile is cached after first successful load.

    Args:
        profile_path: Explicit path to TECH_PROFILE.yaml
        ssot_path: Path to SSoT directory
        use_cache: Whether to use cached profile (default True)

    Returns:
        TechProfile if found and valid, None otherwise
    """
    global _tech_profile_cache

    # Check cache first
    cache_key = profile_path or ssot_path or "default"
    if use_cache and cache_key in _tech_profile_cache:
        return _tech_profile_cache[cache_key]

    # Try explicit path
    if profile_path:
        path = Path(profile_path)
        if path.exists():
            try:
                profile = TechProfile.from_yaml(path.read_text())
                _tech_profile_cache[cache_key] = profile
                return profile
            except Exception:
                pass  # Fall through to other options

    # Try SSoT path
    if ssot_path:
        default = Path(ssot_path) / "TECH_PROFILE.yaml"
        if default.exists():
            try:
                profile = TechProfile.from_yaml(default.read_text())
                _tech_profile_cache[cache_key] = profile
                return profile
            except Exception:
                pass

    # Try common locations
    common_paths = [
        Path(".claude/PM/SSoT/TECH_PROFILE.yaml"),
        Path("TECH_PROFILE.yaml"),
    ]
    for path in common_paths:
        if path.exists():
            try:
                profile = TechProfile.from_yaml(path.read_text())
                _tech_profile_cache["default"] = profile
                return profile
            except Exception:
                pass

    return None


def clear_tech_profile_cache() -> None:
    """Clear the tech profile cache.

    Useful when the profile file has been updated and needs reloading.
    """
    global _tech_profile_cache
    _tech_profile_cache.clear()


def query_past_failures(
    phase_name: str,
    hc_log_path: Optional[str] = None,
    working_dir: Optional[str] = None,
) -> str:
    """Search HC-LOG for past failures related to this phase (ADR-021).

    Per ADR-021 Section E (Strategist Memory Check):
    "Before planning, search `.claude/PM/HC-LOG/` for similar past attempts.
    Query: 'Has the user rejected this pattern before?' If yes, note in BLOCKER_REPORT."

    Args:
        phase_name: Name of the phase being planned
        hc_log_path: Optional explicit path to HC-LOG directory
        working_dir: Optional working directory for ScoutAgent

    Returns:
        Formatted string with past failure context, or empty string if none found.
    """
    try:
        from orchestrator.scout import ScoutAgent
    except ImportError:
        logger.warning("ScoutAgent not available for memory check")
        return ""

    # Determine HC-LOG path
    log_path = hc_log_path or ".claude/PM/HC-LOG"
    log_dir = Path(log_path)
    if not log_dir.exists():
        logger.debug(f"HC-LOG directory not found: {log_dir}")
        return ""

    # Initialize ScoutAgent
    scout = ScoutAgent(
        working_dir=working_dir or ".",
        timeout=15.0,
        max_results_per_pattern=10,
    )

    if not scout.is_available():
        logger.warning("ScoutAgent not available (ripgrep missing), skipping memory check")
        return ""

    # Build queries for past failures
    queries = [
        f"failures related to {phase_name}",
        "rejected patterns",
        "user-rejected",
        "blocked tasks",
    ]

    results = []
    for query in queries:
        try:
            report = scout.query(query, search_path=str(log_dir))
            if report.total_matches > 0:
                results.append(f"### Memory: {query}")
                results.append(report.summary)
                for result in report.results[:2]:
                    for match in result.matches[:3]:
                        results.append(f"  - {result.file_path}:{match.line}: {match.content[:80]}")
                results.append("")
        except Exception as e:
            logger.debug(f"Memory query failed for '{query}': {e}")
            continue

    if results:
        logger.info(f"ScoutAgent found {len(results)} memory check results for {phase_name}")
        return "\n## Past Failures (ADR-021 Memory Check)\n\n" + "\n".join(results)

    return ""


class StrategistError(Exception):
    """Raised when Strategist invocation fails."""
    pass


class StrategistBlockedError(Exception):
    """Raised when Strategist determines phase is BLOCKED."""

    def __init__(self, message: str, report: str):
        super().__init__(message)
        self.report = report


@dataclass
class StrategistResult:
    """Result of Strategist invocation.

    Attributes:
        status: GO or BLOCKED
        brief: Parsed STRATEGIC_BRIEF if GO, None if BLOCKED
        report: BLOCKER_REPORT markdown if BLOCKED, None if GO
        latency_ms: Request time in milliseconds
    """
    status: str
    brief: Optional[dict]
    report: Optional[str]
    latency_ms: int


def load_prompt_template() -> str:
    """Load the Strategist prompt template."""
    # New SSoT location: .claude/prompts/planning/strategist.md
    # Navigate from orchestrator/planning/ -> orchestrator/ -> project_root/ -> .claude/
    template_path = Path(__file__).parent.parent.parent / ".claude" / "prompts" / "planning" / "strategist.md"
    if not template_path.exists():
        raise StrategistError(f"Strategist prompt template not found: {template_path}")
    return template_path.read_text()


def load_context_files(
    northstar_path: str,
    roadmap_path: str,
    context_path: Optional[str] = None,
    skeleton_path: Optional[str] = None,
    tech_profile_path: Optional[str] = None,
    brownfield_context_path: Optional[str] = None,
    phase_name: Optional[str] = None,
    hc_log_path: Optional[str] = None,
) -> dict[str, str]:
    """Load context files for Strategist.

    Args:
        northstar_path: Path to NORTHSTAR.md
        roadmap_path: Path to ROADMAP.yaml
        context_path: Optional path to context.yaml
        skeleton_path: Optional path to SKELETON.yaml (ADR-012)
        tech_profile_path: Optional path to TECH_PROFILE.yaml
        brownfield_context_path: Optional path to BROWNFIELD_CONTEXT.md
        phase_name: Optional phase name for ADR-021 memory check
        hc_log_path: Optional path to HC-LOG directory for memory check

    Returns:
        Dict with loaded file contents
    """
    result = {}

    # Load NORTHSTAR
    ns_path = Path(northstar_path)
    if not ns_path.exists():
        raise StrategistError(f"NORTHSTAR not found: {northstar_path}")
    result["northstar_content"] = ns_path.read_text()

    # Load ROADMAP
    rm_path = Path(roadmap_path)
    if not rm_path.exists():
        raise StrategistError(f"ROADMAP not found: {roadmap_path}")
    result["roadmap_content"] = rm_path.read_text()

    # Load context (optional)
    if context_path:
        ctx_path = Path(context_path)
        if ctx_path.exists():
            result["recent_context"] = ctx_path.read_text()
        else:
            result["recent_context"] = "(No recent context available)"
    else:
        result["recent_context"] = "(No context file specified)"

    # Load skeleton (optional, ADR-012) - using shared load_skeleton with truncation
    ssot_path = str(Path(northstar_path).parent)
    result["skeleton_content"] = load_skeleton(
        skeleton_path=skeleton_path,
        ssot_path=ssot_path,
    )

    # Load tech profile (optional, graceful if missing)
    ssot_path = str(Path(northstar_path).parent)
    tech_profile = load_tech_profile(
        profile_path=tech_profile_path,
        ssot_path=ssot_path,
    )
    if tech_profile:
        result["tech_profile_content"] = tech_profile.to_context_string()
    else:
        result["tech_profile_content"] = "(No tech profile available)"

    # Load brownfield context (optional, BMad Feature 5)
    result["brownfield_context"] = load_brownfield_context(
        brownfield_context_path, Path(northstar_path).parent
    )

    # ADR-021: Memory check for past failures
    if phase_name:
        memory_context = query_past_failures(
            phase_name=phase_name,
            hc_log_path=hc_log_path,
            working_dir=str(Path(northstar_path).parent.parent.parent),  # Project root
        )
        result["memory_context"] = memory_context
    else:
        result["memory_context"] = ""

    return result


def load_brownfield_context(
    explicit_path: Optional[str] = None,
    ssot_dir: Optional[Path] = None,
) -> str:
    """Load brownfield context from BROWNFIELD_CONTEXT.md.

    Brownfield context provides risk-aware planning information for
    existing codebases including:
    - Detected patterns (frameworks, conventions)
    - Integration boundaries
    - Critical paths (don't-touch zones)
    - Git hotspots

    Args:
        explicit_path: Explicit path to BROWNFIELD_CONTEXT.md
        ssot_dir: SSoT directory to search for the file

    Returns:
        Brownfield context content or placeholder message
    """
    # Try explicit path first
    if explicit_path:
        path = Path(explicit_path)
        if path.exists():
            content = path.read_text()
            # Check if it's a real context (not empty template)
            if "**Generated:**" in content and "(auto-generated" not in content:
                return content

    # Try default SSoT location
    if ssot_dir:
        default_path = Path(ssot_dir) / "BROWNFIELD_CONTEXT.md"
        if default_path.exists():
            content = default_path.read_text()
            # Check if it's a real context (not empty template)
            if "**Generated:**" in content and "(auto-generated" not in content:
                return content

    # Try common locations relative to CWD
    common_paths = [
        Path(".claude/PM/SSoT/BROWNFIELD_CONTEXT.md"),
        Path("BROWNFIELD_CONTEXT.md"),
    ]
    for path in common_paths:
        if path.exists():
            content = path.read_text()
            if "**Generated:**" in content and "(auto-generated" not in content:
                return content

    return "(No brownfield context available - run 'hc brownfield generate' for existing codebases)"


def format_strategist_prompt(
    template: str,
    phase_name: str,
    context: dict[str, str],
    phase_requirements: str = "",
) -> str:
    """Format the Strategist prompt with context.

    Args:
        template: Raw prompt template
        phase_name: Name of the phase to plan
        context: Dict from load_context_files
        phase_requirements: Optional additional requirements

    Returns:
        Formatted prompt string
    """
    # ADR-021: Include memory context (past failures) in recent_context
    recent_context = context["recent_context"]
    memory_context = context.get("memory_context", "")
    if memory_context:
        recent_context = f"{recent_context}\n\n{memory_context}"

    return template.format(
        northstar_content=context["northstar_content"],
        roadmap_content=context["roadmap_content"],
        recent_context=recent_context,
        skeleton_content=context.get("skeleton_content", "(No skeleton available)"),
        tech_profile_content=context.get("tech_profile_content", "(No tech profile available)"),
        brownfield_context=context.get("brownfield_context", "(No brownfield context available)"),
        current_phase_name=phase_name,
        phase_name=phase_name,  # Also used in output examples
        phase_id=phase_name,  # Used in re-run instruction
        phase_requirements=phase_requirements or "(No additional requirements)",
    )


def parse_strategist_response(response: str) -> StrategistResult:
    """Parse Strategist response into structured result.

    The response is either:
    - YAML (STRATEGIC_BRIEF) if status: GO
    - Markdown (BLOCKER_REPORT) if status: BLOCKED

    Args:
        response: Raw response from Pro model

    Returns:
        StrategistResult with parsed content
    """
    # Try to parse as YAML first
    try:
        # Check if response contains YAML code block
        if "```yaml" in response:
            import re
            yaml_match = re.search(r"```yaml\n(.*?)```", response, re.DOTALL)
            if yaml_match:
                yaml_content = yaml_match.group(1)
                brief = yaml.safe_load(yaml_content)
            else:
                brief = yaml.safe_load(response)
        else:
            brief = yaml.safe_load(response)

        if isinstance(brief, dict) and "status" in brief:
            if brief["status"] == "GO":
                return StrategistResult(
                    status="GO",
                    brief=brief,
                    report=None,
                    latency_ms=0,  # Set by caller
                )
            elif brief["status"] == "BLOCKED":
                return StrategistResult(
                    status="BLOCKED",
                    brief=None,
                    report=response,
                    latency_ms=0,
                )
    except yaml.YAMLError:
        pass

    # Check if it's a Markdown BLOCKER_REPORT
    if "# Blocker Report" in response or "## Status: BLOCKED" in response:
        return StrategistResult(
            status="BLOCKED",
            brief=None,
            report=response,
            latency_ms=0,
        )

    # Default: assume it's a GO with non-standard format
    return StrategistResult(
        status="GO",
        brief={"raw_response": response},
        report=None,
        latency_ms=0,
    )


def invoke_strategist(
    phase_name: str,
    northstar_path: str,
    roadmap_path: str,
    context_path: Optional[str] = None,
    skeleton_path: Optional[str] = None,
    tech_profile_path: Optional[str] = None,
    brownfield_context_path: Optional[str] = None,
    phase_requirements: str = "",
    timeout: float = 120.0,
    workdir: Optional[str] = None,
) -> StrategistResult:
    """Invoke the Strategist agent via Pro proxy.

    Args:
        phase_name: Name of the phase to plan (e.g., "PHASE-011: Planning Loops")
        northstar_path: Path to NORTHSTAR.md
        roadmap_path: Path to ROADMAP.yaml
        context_path: Optional path to context.yaml
        skeleton_path: Optional path to SKELETON.yaml (ADR-012)
        tech_profile_path: Optional path to TECH_PROFILE.yaml
        brownfield_context_path: Optional path to BROWNFIELD_CONTEXT.md (BMad Feature 5)
        phase_requirements: Additional requirements text
        timeout: Request timeout in seconds
        workdir: Working directory for proxy (defaults to /tmp)

    Returns:
        StrategistResult with status, brief, and/or report

    Raises:
        StrategistError: If invocation fails
    """
    # Load template and context (ADR-021: include phase_name for memory check)
    template = load_prompt_template()
    context = load_context_files(
        northstar_path, roadmap_path, context_path, skeleton_path,
        tech_profile_path, brownfield_context_path,
        phase_name=phase_name,  # ADR-021: Memory check
    )

    # Format prompt
    prompt = format_strategist_prompt(template, phase_name, context, phase_requirements)

    # Prompt size safety check
    prompt_size = len(prompt)
    if prompt_size > MAX_PROMPT_SIZE:
        raise StrategistError(
            f"Prompt too large: {prompt_size:,} bytes exceeds {MAX_PROMPT_SIZE:,} byte limit. "
            f"Skeleton may need further reduction or manual summarization."
        )
    if prompt_size > PROMPT_SIZE_WARNING_THRESHOLD:
        logger.warning(
            f"Strategist prompt is large: {prompt_size:,} bytes "
            f"(warning threshold: {PROMPT_SIZE_WARNING_THRESHOLD:,}). "
            f"Consider reducing skeleton or context size."
        )
    else:
        logger.debug(f"Strategist prompt size: {prompt_size:,} bytes")

    # Get Pro proxy config
    config = get_proxy_config("pro")

    # Build request payload
    payload = {
        "prompt": prompt,
        "workdir": workdir or "/tmp",
    }

    # Send request
    start = time.time()
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{config.base_url}/prompt",
                json=payload,
            )
            latency_ms = int((time.time() - start) * 1000)

            if response.status_code != 200:
                raise StrategistError(
                    f"Pro proxy returned {response.status_code}: {response.text}"
                )

            data = response.json()
            raw_response = data.get("response", "")

            # Parse response
            result = parse_strategist_response(raw_response)
            result.latency_ms = latency_ms

            return result

    except httpx.TimeoutException:
        raise StrategistError(f"Strategist request timed out after {timeout}s")
    except httpx.ConnectError as e:
        raise StrategistError(f"Failed to connect to Pro proxy: {e}")
    except Exception as e:
        raise StrategistError(f"Strategist invocation failed: {e}")


def save_brief(brief: dict, output_path: str) -> str:
    """Save STRATEGIC_BRIEF to file.

    Args:
        brief: Parsed brief dict
        output_path: Path to save YAML file

    Returns:
        Path to saved file
    """
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, "w") as f:
        yaml.dump(brief, f, default_flow_style=False, sort_keys=False)

    return str(output)


def save_blocker_report(report: str, output_path: str) -> str:
    """Save BLOCKER_REPORT to file.

    Args:
        report: Markdown report content
        output_path: Path to save MD file

    Returns:
        Path to saved file
    """
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report)
    return str(output)
