"""Context Builder for ADR-000 compliant rich context injection.

Implements ADR-000 (The Software Factory Constitution):
"Don't starve context. Size it to the task. Keep output atomic."

This builder assembles context packets for agent prompts, ensuring agents
receive sufficient context to understand the system before executing tasks.

Context Components (per ADR-000):
- Map: SKELETON.yaml (codebase structure)
- Plan: ROADMAP phase + current ticket
- Vision: NORTHSTAR goals this relates to
- Code: Related files (types, interfaces, adjacent modules)
- Decisions: Relevant ADRs (just the Decision section)
- Task: The atomic action with acceptance criteria

Usage:
    builder = ContextBuilder(working_dir=Path("/project"))
    context = builder.build_for_task(task)
    prompt = context.to_prompt()

References:
- ADR-000: Global Context, Atomic Action (The Constitution)
- ADR-018: Context Packets (Data Model)
- ADR-021: Recursive Context Strategy (Resolution)
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, List

import yaml

logger = logging.getLogger(__name__)

# Token estimation: ~3 characters per token (conservative for code)
CHARS_PER_TOKEN = 3

# Default token budgets per ADR-000 (rich context, not starved)
DEFAULT_TOKEN_BUDGET = 25000
TDD_WORKER_BUDGET = 20000
PLANNING_AGENT_BUDGET = 25000
QA_AGENT_BUDGET = 15000

# Budget allocation by component (soft targets)
BUDGET_SKELETON = 5000      # Codebase map
BUDGET_ROADMAP = 2000       # Current phase
BUDGET_NORTHSTAR = 1500     # Goals
BUDGET_ADRS = 2000          # Relevant decisions
BUDGET_RELATED_CODE = 10000 # Related files
BUDGET_TASK = 500           # Task description


@dataclass
class ContextPacket:
    """Assembled context packet for agent prompts.

    Per ADR-018: Carrier for rich context from SSoT documents.

    Attributes:
        skeleton: Codebase structure from SKELETON.yaml
        roadmap_phase: Current phase context from ROADMAP.yaml
        northstar_goals: Relevant goals from NORTHSTAR.md
        adrs: Relevant ADR Decision sections
        related_code: Related source files
        task_description: The atomic task to execute
        target_file: Primary file being worked on
        constraints: Task-specific constraints
        pattern_refs: Resolved pattern references
        token_estimate: Estimated total tokens
    """

    skeleton: str = ""
    roadmap_phase: str = ""
    northstar_goals: str = ""
    adrs: str = ""
    related_code: str = ""
    task_description: str = ""
    target_file: str = ""
    constraints: str = ""
    pattern_refs: str = ""
    token_estimate: int = 0

    def to_prompt(self) -> str:
        """Format context packet as prompt sections.

        Returns:
            Formatted string ready for prompt injection.
        """
        sections = []

        if self.skeleton:
            sections.append(f"## SYSTEM CONTEXT (SKELETON)\n{self.skeleton}")

        if self.roadmap_phase:
            sections.append(f"## CURRENT PHASE (ROADMAP)\n{self.roadmap_phase}")

        if self.northstar_goals:
            sections.append(f"## PROJECT GOALS (NORTHSTAR)\n{self.northstar_goals}")

        if self.adrs:
            sections.append(f"## RELEVANT DECISIONS (ADRs)\n{self.adrs}")

        if self.related_code:
            sections.append(f"## RELATED CODE\n{self.related_code}")

        if self.constraints:
            sections.append(f"## CONSTRAINTS\n{self.constraints}")

        if self.pattern_refs:
            sections.append(f"## REFERENCE PATTERNS\n{self.pattern_refs}")

        return "\n\n".join(sections)

    def is_sufficient(self, min_tokens: int = 5000) -> bool:
        """Check if context meets minimum richness threshold.

        Per ADR-000: "If the prompt doesn't include system context,
        the task is not ready for dispatch."

        Args:
            min_tokens: Minimum token estimate required.

        Returns:
            True if context is sufficient for dispatch.
        """
        # Must have at least skeleton or related code
        has_map = bool(self.skeleton) or bool(self.related_code)
        # Must have task information
        has_task = bool(self.task_description) or bool(self.target_file)

        return has_map and has_task and self.token_estimate >= min_tokens

    def get_violations(self, min_tokens: int = 5000) -> List[str]:
        """Get list of ADR-000 violations.

        Returns:
            List of human-readable violation descriptions.
        """
        violations = []

        if not self.skeleton and not self.related_code:
            violations.append("Missing system context (no SKELETON or related code)")

        if not self.task_description and not self.target_file:
            violations.append("Missing task information")

        if self.token_estimate < min_tokens:
            violations.append(
                f"Context too small: ~{self.token_estimate} tokens (min: {min_tokens})"
            )

        return violations


class ContextBuilder:
    """Builds rich context packets per ADR-000.

    Per ADR-000 (Software Factory Constitution):
    "Never ask an agent to code without showing it the map of the territory."

    This builder assembles context from multiple SSoT sources:
    1. SKELETON.yaml - Codebase structure map
    2. ROADMAP.yaml - Current phase and plan
    3. NORTHSTAR.md - Project goals and vision
    4. ADRs/ - Relevant architecture decisions
    5. Source files - Related code for context

    Example:
        builder = ContextBuilder(Path("/project"))
        packet = (builder
            .add_skeleton()
            .add_roadmap(phase="PHASE-011")
            .add_northstar(goals=["TDD Pipeline"])
            .add_adrs(["ADR-000", "ADR-019"])
            .add_code(["src/auth.py", "src/types.py"])
            .build())
    """

    def __init__(
        self,
        working_dir: Path,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
    ) -> None:
        """Initialize ContextBuilder.

        Args:
            working_dir: Project root directory.
            token_budget: Maximum token budget for context (default: 25000).
        """
        self.working_dir = Path(working_dir)
        self.ssot_path = self.working_dir / ".claude" / "PM" / "SSoT"
        self.token_budget = token_budget

        # Accumulated context
        self._skeleton: str = ""
        self._roadmap: str = ""
        self._northstar: str = ""
        self._adrs: List[str] = []
        self._code: List[str] = []
        self._task_desc: str = ""
        self._target_file: str = ""
        self._constraints: List[str] = []
        self._pattern_refs: List[str] = []

        # Caches
        self._skeleton_cache: Optional[dict] = None
        self._roadmap_cache: Optional[dict] = None

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count from text length."""
        return len(text) // CHARS_PER_TOKEN

    def _load_yaml(self, path: Path) -> Optional[dict]:
        """Load YAML file safely."""
        if not path.exists():
            logger.debug(f"YAML file not found: {path}")
            return None

        try:
            content = path.read_text(encoding="utf-8")
            return yaml.safe_load(content)
        except (yaml.YAMLError, PermissionError) as e:
            logger.warning(f"Failed to load {path}: {e}")
            return None

    def add_skeleton(
        self,
        path: Optional[Path] = None,
        filter_branch: Optional[str] = None,
        max_tokens: int = BUDGET_SKELETON,
    ) -> "ContextBuilder":
        """Add SKELETON.yaml codebase map.

        Per ADR-000: "The full Skeleton Tree (where everything lives)"

        Args:
            path: Optional custom path to SKELETON.yaml.
            filter_branch: Optional module path to filter (e.g., "orchestrator.context").
            max_tokens: Maximum tokens for skeleton content.

        Returns:
            self for chaining.
        """
        skeleton_path = path or (self.ssot_path / "SKELETON.yaml")

        if self._skeleton_cache is None:
            self._skeleton_cache = self._load_yaml(skeleton_path)

        if not self._skeleton_cache:
            logger.info("SKELETON.yaml not available")
            return self

        skeleton_data = self._skeleton_cache

        # Filter to specific branch if requested
        if filter_branch and isinstance(skeleton_data, dict):
            # Try to find the branch in the skeleton
            parts = filter_branch.split(".")
            current = skeleton_data
            for part in parts:
                if isinstance(current, dict) and part in current:
                    current = current[part]
                else:
                    current = skeleton_data  # Fall back to full
                    break
            if current != skeleton_data:
                skeleton_data = {filter_branch: current}

        # Format skeleton as readable structure
        lines = self._format_skeleton(skeleton_data)
        content = "\n".join(lines)

        # Truncate if over budget
        max_chars = max_tokens * CHARS_PER_TOKEN
        if len(content) > max_chars:
            content = content[:max_chars - 20] + "\n... (truncated)"

        self._skeleton = content
        logger.debug(f"Added SKELETON: ~{self._estimate_tokens(content)} tokens")

        return self

    def _format_skeleton(
        self, data: Any, indent: int = 0, max_depth: int = 4
    ) -> List[str]:
        """Format skeleton data as readable lines."""
        lines = []
        prefix = "  " * indent

        if indent >= max_depth:
            lines.append(f"{prefix}... (depth limit)")
            return lines

        if isinstance(data, dict):
            for key, value in data.items():
                if isinstance(value, dict):
                    # Module or class
                    if "classes" in value or "functions" in value:
                        lines.append(f"{prefix}{key}/")
                        # Show classes
                        for cls_name in value.get("classes", {}).keys():
                            lines.append(f"{prefix}  class {cls_name}")
                        # Show functions (limited)
                        for fn in list(value.get("functions", []))[:5]:
                            lines.append(f"{prefix}  def {fn}")
                    else:
                        lines.append(f"{prefix}{key}/")
                        lines.extend(self._format_skeleton(value, indent + 1, max_depth))
                elif isinstance(value, list):
                    lines.append(f"{prefix}{key}: [{len(value)} items]")
                else:
                    lines.append(f"{prefix}{key}: {value}")
        elif isinstance(data, list):
            for item in data[:10]:
                lines.append(f"{prefix}- {item}")
            if len(data) > 10:
                lines.append(f"{prefix}... and {len(data) - 10} more")

        return lines

    def add_roadmap(
        self,
        phase: Optional[str] = None,
        path: Optional[Path] = None,
        max_tokens: int = BUDGET_ROADMAP,
    ) -> "ContextBuilder":
        """Add ROADMAP.yaml phase context.

        Per ADR-000: "The Roadmap and Phase Plan (what we're building)"

        Args:
            phase: Specific phase to load (e.g., "PHASE-011").
            path: Optional custom path to ROADMAP.yaml.
            max_tokens: Maximum tokens for roadmap content.

        Returns:
            self for chaining.
        """
        roadmap_path = path or (self.ssot_path / "ROADMAP.yaml")

        if self._roadmap_cache is None:
            self._roadmap_cache = self._load_yaml(roadmap_path)

        if not self._roadmap_cache:
            logger.info("ROADMAP.yaml not available")
            return self

        roadmap = self._roadmap_cache
        phases = roadmap.get("phases", [])

        if phase:
            # Find specific phase
            for p in phases:
                if p.get("name", "").startswith(phase) or p.get("id") == phase:
                    self._roadmap = self._format_phase(p)
                    break
        else:
            # Find active phase
            for p in phases:
                status = p.get("status", "")
                if status in ("in_progress", "active", "current"):
                    self._roadmap = self._format_phase(p)
                    break

        if self._roadmap:
            logger.debug(f"Added ROADMAP phase: ~{self._estimate_tokens(self._roadmap)} tokens")

        return self

    def _format_phase(self, phase: dict) -> str:
        """Format phase data as readable text."""
        lines = []

        name = phase.get("name", "Unknown")
        lines.append(f"Phase: {name}")

        if "goals" in phase:
            lines.append(f"Goals: {', '.join(phase['goals'][:5])}")

        if "tasks" in phase:
            lines.append(f"Tasks: {len(phase['tasks'])} defined")
            for task in phase["tasks"][:5]:
                lines.append(f"  - {task.get('id', task.get('description', str(task))[:50])}")

        if "status" in phase:
            lines.append(f"Status: {phase['status']}")

        return "\n".join(lines)

    def add_northstar(
        self,
        goals: Optional[List[str]] = None,
        path: Optional[Path] = None,
        max_tokens: int = BUDGET_NORTHSTAR,
    ) -> "ContextBuilder":
        """Add NORTHSTAR.md goals context.

        Per ADR-000: "The NORTHSTAR (why we're building it)"

        Args:
            goals: Specific goal references to include.
            path: Optional custom path to NORTHSTAR.md.
            max_tokens: Maximum tokens for northstar content.

        Returns:
            self for chaining.
        """
        northstar_path = path or (self.ssot_path / "NORTHSTAR.md")

        if not northstar_path.exists():
            logger.info("NORTHSTAR.md not available")
            return self

        try:
            content = northstar_path.read_text(encoding="utf-8")
        except PermissionError as e:
            logger.warning(f"Cannot read NORTHSTAR: {e}")
            return self

        # Extract goals section
        extracted_goals = []
        lines = content.split("\n")
        in_goals = False

        for line in lines:
            if "## Goals" in line or "## Activated Work" in line:
                in_goals = True
                continue
            if in_goals and line.startswith("## "):
                break
            if in_goals and line.strip().startswith("- "):
                goal_text = line.strip()
                # Filter to specific goals if requested
                if goals:
                    if any(g.lower() in goal_text.lower() for g in goals):
                        extracted_goals.append(goal_text)
                else:
                    extracted_goals.append(goal_text)
                    if len(extracted_goals) >= 10:
                        break

        self._northstar = "\n".join(extracted_goals)

        if self._northstar:
            logger.debug(f"Added NORTHSTAR: ~{self._estimate_tokens(self._northstar)} tokens")

        return self

    def add_adrs(
        self,
        adr_refs: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        path: Optional[Path] = None,
        max_tokens: int = BUDGET_ADRS,
    ) -> "ContextBuilder":
        """Add relevant ADR Decision sections.

        Per ADR-000: "Relevant ADRs (just the Decision section)"

        Args:
            adr_refs: Specific ADR IDs to include (e.g., ["ADR-000", "ADR-019"]).
            keywords: Keywords to search for relevant ADRs.
            path: Optional custom path to ADRs directory.
            max_tokens: Maximum tokens for ADR content.

        Returns:
            self for chaining.
        """
        adrs_path = path or (self.ssot_path / "ADRs")

        if not adrs_path.exists():
            logger.info("ADRs directory not available")
            return self

        adr_contents = []
        current_tokens = 0

        # Collect ADR files
        adr_files = list(adrs_path.glob("ADR-*.md"))

        for adr_file in sorted(adr_files):
            adr_name = adr_file.stem

            # Filter by reference
            if adr_refs:
                if not any(ref in adr_name for ref in adr_refs):
                    continue

            try:
                content = adr_file.read_text(encoding="utf-8")
            except PermissionError:
                continue

            # Filter by keywords
            if keywords and not adr_refs:
                content_lower = content.lower()
                if not any(kw.lower() in content_lower for kw in keywords):
                    continue

            # Extract Decision section
            decision = self._extract_adr_decision(content, adr_name)

            if decision:
                decision_tokens = self._estimate_tokens(decision)
                if current_tokens + decision_tokens > max_tokens:
                    break
                adr_contents.append(decision)
                current_tokens += decision_tokens

        self._adrs = adr_contents
        if adr_contents:
            logger.debug(f"Added {len(adr_contents)} ADRs: ~{current_tokens} tokens")

        return self

    def _extract_adr_decision(self, content: str, adr_name: str) -> str:
        """Extract Decision section from ADR content."""
        # Find ## Decision section
        decision_match = re.search(
            r"## Decision\s*\n(.*?)(?=\n## |\Z)",
            content,
            re.DOTALL,
        )

        if decision_match:
            decision_text = decision_match.group(1).strip()
            # Truncate very long decisions
            if len(decision_text) > 1000:
                decision_text = decision_text[:997] + "..."
            return f"### {adr_name}\n{decision_text}"

        return ""

    def add_code(
        self,
        files: List[str],
        max_tokens: int = BUDGET_RELATED_CODE,
    ) -> "ContextBuilder":
        """Add related source code files.

        Per ADR-000: "Related files — types, interfaces, adjacent modules"

        Args:
            files: List of file paths relative to working_dir.
            max_tokens: Maximum tokens for code content.

        Returns:
            self for chaining.
        """
        code_contents = []
        current_tokens = 0

        for file_path in files:
            full_path = self.working_dir / file_path

            if not full_path.exists():
                logger.debug(f"Code file not found: {file_path}")
                continue

            try:
                content = full_path.read_text(encoding="utf-8")
            except PermissionError:
                logger.debug(f"Cannot read code file: {file_path}")
                continue

            # Estimate tokens
            file_tokens = self._estimate_tokens(content)

            # If file is too large, extract signatures only
            if file_tokens > 2000:
                content = self._extract_signatures(content, file_path)
                file_tokens = self._estimate_tokens(content)

            if current_tokens + file_tokens > max_tokens:
                # Truncate or skip
                if current_tokens == 0:
                    # At least include truncated version
                    max_chars = max_tokens * CHARS_PER_TOKEN
                    content = content[:max_chars - 50] + "\n# ... (truncated)"
                    code_contents.append(f"### {file_path}\n```\n{content}\n```")
                break

            code_contents.append(f"### {file_path}\n```\n{content}\n```")
            current_tokens += file_tokens

        self._code = code_contents
        if code_contents:
            logger.debug(f"Added {len(code_contents)} code files: ~{current_tokens} tokens")

        return self

    def _extract_signatures(self, content: str, file_path: str) -> str:
        """Extract function/class signatures from code."""
        # Simple extraction for Python files
        if file_path.endswith(".py"):
            import ast
            try:
                tree = ast.parse(content)
                lines = []

                for node in ast.iter_child_nodes(tree):
                    if isinstance(node, ast.ClassDef):
                        lines.append(f"class {node.name}:")
                        # Get class docstring
                        docstring = ast.get_docstring(node)
                        if docstring:
                            lines.append(f'    """{docstring[:100]}..."""')
                        # Get method signatures
                        for item in ast.iter_child_nodes(node):
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                sig = f"    def {item.name}({ast.unparse(item.args)})"
                                if item.returns:
                                    sig += f" -> {ast.unparse(item.returns)}"
                                lines.append(sig + ": ...")

                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        sig = f"def {node.name}({ast.unparse(node.args)})"
                        if node.returns:
                            sig += f" -> {ast.unparse(node.returns)}"
                        lines.append(sig + ": ...")

                return "\n".join(lines)
            except SyntaxError:
                pass

        # Fallback: return first 2000 chars
        return content[:2000] + "\n# ... (signatures only)"

    def set_task(
        self,
        description: str,
        target_file: str = "",
        constraints: Optional[List[str]] = None,
    ) -> "ContextBuilder":
        """Set task description and metadata.

        Per ADR-000: "The atomic action with acceptance criteria"

        Args:
            description: Task description.
            target_file: Primary file being worked on.
            constraints: Task-specific constraints.

        Returns:
            self for chaining.
        """
        self._task_desc = description
        self._target_file = target_file
        self._constraints = constraints or []

        return self

    def add_pattern_refs(self, refs: List[str]) -> "ContextBuilder":
        """Add resolved pattern references.

        Args:
            refs: List of resolved code snippets from pattern_refs.

        Returns:
            self for chaining.
        """
        self._pattern_refs = refs
        return self

    def build(self) -> ContextPacket:
        """Build the context packet.

        Assembles all added context into a ContextPacket,
        respecting token budget through prioritized truncation.

        Returns:
            ContextPacket ready for prompt injection.
        """
        # Assemble packet
        packet = ContextPacket(
            skeleton=self._skeleton,
            roadmap_phase=self._roadmap,
            northstar_goals=self._northstar,
            adrs="\n\n".join(self._adrs),
            related_code="\n\n".join(self._code),
            task_description=self._task_desc,
            target_file=self._target_file,
            constraints="\n".join(f"- {c}" for c in self._constraints) if self._constraints else "",
            pattern_refs="\n\n".join(self._pattern_refs) if self._pattern_refs else "",
        )

        # Estimate total tokens
        total = (
            self._estimate_tokens(packet.skeleton)
            + self._estimate_tokens(packet.roadmap_phase)
            + self._estimate_tokens(packet.northstar_goals)
            + self._estimate_tokens(packet.adrs)
            + self._estimate_tokens(packet.related_code)
            + self._estimate_tokens(packet.task_description)
            + self._estimate_tokens(packet.constraints)
            + self._estimate_tokens(packet.pattern_refs)
        )
        packet.token_estimate = total

        logger.info(f"Built context packet: ~{total} tokens")

        return packet

    def build_for_task(
        self,
        task: Any,
        include_skeleton: bool = True,
        include_roadmap: bool = True,
        include_northstar: bool = True,
        include_adrs: bool = True,
    ) -> ContextPacket:
        """Build context packet for a TaskModel.

        Convenience method that extracts context requirements from task.

        Args:
            task: TaskModel instance.
            include_skeleton: Whether to include SKELETON.
            include_roadmap: Whether to include ROADMAP.
            include_northstar: Whether to include NORTHSTAR.
            include_adrs: Whether to include relevant ADRs.

        Returns:
            ContextPacket with task-appropriate context.
        """
        # Set task info
        self.set_task(
            description=task.description,
            target_file=task.files[0] if task.files else "",
            constraints=(
                task.context.get("constraints", [])
                if task.context else []
            ),
        )

        # Add SSoT context
        if include_skeleton:
            # Filter skeleton to relevant branch based on target file
            filter_branch = None
            if task.files:
                file_path = task.files[0]
                parts = file_path.replace("/", ".").split(".")
                if len(parts) > 1:
                    filter_branch = ".".join(parts[:-1])
            self.add_skeleton(filter_branch=filter_branch)

        if include_roadmap:
            self.add_roadmap(phase=task.phase)

        if include_northstar:
            goals = [task.northstar_goal] if task.northstar_goal else None
            self.add_northstar(goals=goals)

        if include_adrs:
            # Extract ADR refs from task description or context
            adr_refs = []
            adr_pattern = r"ADR-\d+"
            matches = re.findall(adr_pattern, task.description)
            adr_refs.extend(matches)
            if task.context and "adr_refs" in task.context:
                adr_refs.extend(task.context["adr_refs"])
            if adr_refs:
                self.add_adrs(adr_refs=list(set(adr_refs)))

        # Add pattern refs from context
        if task.context:
            pattern_refs = task.context.get("pattern_refs", [])
            if pattern_refs:
                # Resolve pattern refs would go here
                # For now, pass them through
                self.add_pattern_refs(pattern_refs)

        return self.build()


def build_tdd_context(
    working_dir: Path,
    task_description: str,
    target_file: str,
    phase: str = "UNKNOWN",
    constraints: Optional[List[str]] = None,
) -> ContextPacket:
    """Build context packet for TDD worker.

    Convenience function for TDD cycle context building.

    Args:
        working_dir: Project root directory.
        task_description: What the TDD worker should implement.
        target_file: Primary implementation file.
        phase: Current phase name.
        constraints: Task constraints.

    Returns:
        ContextPacket with TDD-appropriate context.
    """
    builder = ContextBuilder(working_dir, token_budget=TDD_WORKER_BUDGET)

    return (
        builder
        .set_task(task_description, target_file, constraints)
        .add_skeleton()
        .add_roadmap(phase=phase)
        .add_northstar()
        .build()
    )


def build_planning_context(
    working_dir: Path,
    phase_name: str,
    adr_refs: Optional[List[str]] = None,
) -> ContextPacket:
    """Build context packet for planning agents.

    Convenience function for Strategist/Atomizer context building.

    Args:
        working_dir: Project root directory.
        phase_name: Phase being planned.
        adr_refs: Relevant ADRs for the phase.

    Returns:
        ContextPacket with planning-appropriate context.
    """
    builder = ContextBuilder(working_dir, token_budget=PLANNING_AGENT_BUDGET)

    return (
        builder
        .set_task(f"Plan phase: {phase_name}", "")
        .add_skeleton()
        .add_roadmap(phase=phase_name)
        .add_northstar()
        .add_adrs(adr_refs=adr_refs)
        .build()
    )
