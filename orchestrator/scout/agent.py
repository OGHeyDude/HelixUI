"""Scout Agent for intelligent codebase queries.

ADR Hierarchy (Context Injection):
- ADR-000: The Constitution - WHY rich context matters (philosophy)
- ADR-018: The Data Model - WHAT ContextPacket contains (schema, contracts)
- ADR-021: The Resolution - HOW to populate packets (this agent implements it)

This agent is the primary implementation of ADR-021's resolution strategy.
It fulfills ADR-000's mandate by intelligently retrieving relevant context
that gets assembled into ADR-018's ContextPacket structure.

Per ADR-021: Grep-First Scout with recursion control and budget tracking.

Phases implemented:
- Phase 1: Grep-First Scout using Flash model
- Phase 3: Pre-flight routing (complexity classification)
- Phase 4: Budget tracking (recursion_depth, max_depth)
- Phase 5: Deep-scout escalation to Pro model

This agent:
1. Takes natural language questions about the codebase
2. Classifies query complexity (pre-flight routing)
3. Uses Flash for simple queries, escalates to Pro for complex
4. Tracks recursion depth and enforces budget limits
5. Returns cited, structured results

Usage:
    agent = ScoutAgent(working_dir="/path/to/project")
    report = agent.query("How does authentication work?")
    print(report.summary)
    for result in report.results:
        print(f"{result.file_path}: {len(result.matches)} matches")

References:
- ADR-000: Global Context, Atomic Action (The Constitution)
- ADR-018: Context Packets (Data Model - results feed into packets)
- ADR-021: Recursive Context Strategy (Resolution - we implement this)
"""

import json
import logging
import time
from pathlib import Path
from typing import Optional

import httpx

from orchestrator.config import get_proxy_config, ConfigError
from orchestrator.scout.grep import GrepScout
from orchestrator.scout.types import (
    ScoutMatch,
    ScoutResult,
    ScoutReport,
    ScoutMode,
    QueryComplexity,
    RecursionBudget,
    ScoutConfig,
    EscalationEvent,
)

logger = logging.getLogger(__name__)

# Load prompt template from new SSoT location
# Falls back to old location for backwards compatibility
PROMPT_TEMPLATE_PATH_NEW = Path(__file__).parent.parent.parent / ".claude" / "prompts" / "workers" / "scout-grep.md"
PROMPT_TEMPLATE_PATH_OLD = Path(__file__).parent.parent / "prompts" / "scout_grep.md"

# Use new location if it exists, otherwise fall back to old
PROMPT_TEMPLATE_PATH = PROMPT_TEMPLATE_PATH_NEW if PROMPT_TEMPLATE_PATH_NEW.exists() else PROMPT_TEMPLATE_PATH_OLD


class ScoutAgentError(Exception):
    """Raised when scout agent encounters an error."""
    pass


class ScoutAgent:
    """Intelligent codebase scout using Flash + ripgrep with recursion control.

    Per ADR-021: Grep-First Scout that uses Flash to generate search
    patterns and interpret results. Implements:
    - Pre-flight routing (complexity classification)
    - Budget tracking (recursion depth, agent count, timeouts)
    - Deep-scout escalation to Pro model

    Attributes:
        working_dir: Base directory for searches.
        grep_scout: Underlying ripgrep wrapper.
        timeout: HTTP timeout for API calls.
        config: Scout configuration (routing, budgets).
        budget: Current recursion budget (passed down from parent).
        escalation_log: Record of escalations to Pro model.
    """

    def __init__(
        self,
        working_dir: str = ".",
        timeout: float = 30.0,
        max_results_per_pattern: int = 20,
        config: Optional[ScoutConfig] = None,
        budget: Optional[RecursionBudget] = None,
    ):
        """Initialize the scout agent.

        Args:
            working_dir: Base directory for codebase searches.
            timeout: Timeout in seconds for API calls.
            max_results_per_pattern: Max results to return per pattern.
            config: Scout configuration. Defaults to ScoutConfig().
            budget: Recursion budget. If None, creates new budget from config.
        """
        self.working_dir = Path(working_dir).resolve()
        self.grep_scout = GrepScout()
        self.timeout = timeout
        self.max_results_per_pattern = max_results_per_pattern
        self._prompt_template: Optional[str] = None

        # ADR-021: Configuration and budget tracking
        self.config = config or ScoutConfig()
        self.budget = budget or self.config.create_budget()
        self.escalation_log: list[EscalationEvent] = []
        self._mode: ScoutMode = ScoutMode.LIGHT  # Start in light mode

    def is_available(self) -> bool:
        """Check if scout agent is ready (ripgrep available)."""
        return self.grep_scout.is_available()

    def classify_complexity(self, question: str) -> QueryComplexity:
        """Classify query complexity for pre-flight routing (ADR-021 Phase 3).

        Args:
            question: The natural language question.

        Returns:
            QueryComplexity.SIMPLE or QueryComplexity.COMPLEX
        """
        question_lower = question.lower()

        # Check for complexity keywords
        for keyword in self.config.complexity_keywords:
            if keyword in question_lower:
                return QueryComplexity.COMPLEX

        # Check for multi-part queries (usually complex)
        if "and" in question_lower and "?" in question:
            return QueryComplexity.COMPLEX

        # Default to simple
        return QueryComplexity.SIMPLE

    def get_current_depth(self) -> int:
        """Return current recursion depth."""
        return self.budget.current_depth

    def get_mode(self) -> ScoutMode:
        """Return current scout mode (LIGHT or DEEP)."""
        return self._mode

    def query(
        self,
        question: str,
        search_path: Optional[str] = None,
        force_mode: Optional[ScoutMode] = None,
    ) -> ScoutReport:
        """Query the codebase with a natural language question.

        Per ADR-021: Implements pre-flight routing and budget tracking.

        Args:
            question: Natural language question about the codebase.
            search_path: Optional subdirectory to search. Defaults to working_dir.
            force_mode: Optional mode override (bypass complexity classification).

        Returns:
            ScoutReport with results and citations.

        Raises:
            ScoutAgentError: If query fails.
        """
        if not question.strip():
            return ScoutReport(goal=question, results=[], summary="Empty question")

        # ADR-021 Phase 4: Check budget before proceeding
        if self.budget.is_exhausted():
            return ScoutReport(
                goal=question,
                results=[],
                summary=self.budget.on_budget_exhausted(),
            )

        search_dir = self.working_dir
        if search_path:
            search_dir = self.working_dir / search_path

        if not search_dir.exists():
            return ScoutReport(
                goal=question,
                results=[],
                summary=f"Search path does not exist: {search_path}"
            )

        # Check ripgrep availability
        if not self.is_available():
            return ScoutReport(
                goal=question,
                results=[],
                summary="ripgrep (rg) not available on system"
            )

        # ADR-021 Phase 3: Pre-flight routing
        if force_mode:
            self._mode = force_mode
        else:
            complexity = self.classify_complexity(question)
            self._mode = (
                ScoutMode.DEEP if complexity == QueryComplexity.COMPLEX
                else ScoutMode.LIGHT
            )

        # ADR-021 Phase 5: Escalate to Pro if depth threshold reached
        if self._should_escalate():
            return self._handle_deep_query(question, str(search_dir))

        # Step 1: Generate search patterns using Flash
        patterns = self._generate_patterns(question, str(search_dir))
        if not patterns:
            return ScoutReport(
                goal=question,
                results=[],
                summary="Could not generate search patterns"
            )

        # Step 2: Execute ripgrep searches
        all_matches: dict[str, list[ScoutMatch]] = {}

        for pattern in patterns:
            try:
                raw_results = self.grep_scout.search(pattern, str(search_dir))

                # Group by file and convert to ScoutMatch
                for match in raw_results[:self.max_results_per_pattern]:
                    file_path = match["file"]
                    scout_match = ScoutMatch(
                        line=match["line"],
                        content=match["content"],
                        context=[],  # Could add context lines later
                    )

                    if file_path not in all_matches:
                        all_matches[file_path] = []
                    all_matches[file_path].append(scout_match)

            except Exception as e:
                logger.warning(f"Pattern search failed for '{pattern}': {e}")
                continue

        # Step 3: Build ScoutResults
        results = []
        for file_path, matches in all_matches.items():
            # Dedupe matches by line number
            seen_lines = set()
            unique_matches = []
            for m in matches:
                if m.line not in seen_lines:
                    seen_lines.add(m.line)
                    unique_matches.append(m)

            results.append(ScoutResult(
                file_path=file_path,
                matches=unique_matches,
                metadata={"patterns_used": patterns},
            ))

        # Sort by number of matches (most relevant first)
        results.sort(key=lambda r: len(r.matches), reverse=True)

        # Generate summary
        total_matches = sum(len(r.matches) for r in results)
        summary = self._generate_summary(question, results, total_matches)

        return ScoutReport(
            goal=question,
            results=results,
            summary=summary,
        )

    def _generate_patterns(self, question: str, search_path: str) -> list[str]:
        """Generate ripgrep patterns using Flash model.

        Args:
            question: The natural language question.
            search_path: Path being searched.

        Returns:
            List of ripgrep patterns.
        """
        prompt = self._build_prompt(question, search_path)

        try:
            config = get_proxy_config("flash")
        except ConfigError as e:
            logger.error(f"Failed to get flash proxy config: {e}")
            return self._fallback_patterns(question)

        payload = {
            "prompt": prompt,
            "workdir": "/tmp",  # Isolated workspace
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    f"{config.base_url}/prompt",
                    json=payload,
                )

                if response.status_code != 200:
                    logger.warning(f"Flash proxy returned {response.status_code}")
                    return self._fallback_patterns(question)

                data = response.json()
                content = data.get("response", "")

                # Parse JSON from response
                return self._parse_pattern_response(content)

        except httpx.TimeoutException:
            logger.warning("Flash proxy timeout")
            return self._fallback_patterns(question)
        except httpx.ConnectError:
            logger.warning("Flash proxy not available")
            return self._fallback_patterns(question)
        except Exception as e:
            logger.warning(f"Flash request failed: {e}")
            return self._fallback_patterns(question)

    def _build_prompt(self, question: str, search_path: str) -> str:
        """Build prompt from template."""
        if self._prompt_template is None:
            try:
                self._prompt_template = PROMPT_TEMPLATE_PATH.read_text()
            except FileNotFoundError:
                # Fallback minimal prompt
                self._prompt_template = (
                    "Generate ripgrep patterns for: {question}\n"
                    "Return JSON: {\"patterns\": [...]}"
                )

        return self._prompt_template.replace(
            "{question}", question
        ).replace(
            "{search_path}", search_path
        )

    def _parse_pattern_response(self, content: str) -> list[str]:
        """Parse patterns from Flash response.

        Args:
            content: Raw response from Flash.

        Returns:
            List of patterns, or fallback patterns if parsing fails.
        """
        # Try to extract JSON from response
        try:
            # Look for JSON block in response
            json_start = content.find("{")
            json_end = content.rfind("}") + 1

            if json_start >= 0 and json_end > json_start:
                json_str = content[json_start:json_end]
                data = json.loads(json_str)
                patterns = data.get("patterns", [])

                if patterns and isinstance(patterns, list):
                    # Validate patterns are strings
                    return [str(p) for p in patterns if p]

        except json.JSONDecodeError:
            logger.debug("Failed to parse JSON from Flash response")

        return []

    def _fallback_patterns(self, question: str) -> list[str]:
        """Generate basic patterns without Flash.

        Extracts keywords from question and creates simple patterns.

        Args:
            question: The natural language question.

        Returns:
            List of basic search patterns.
        """
        # Extract potential identifiers (CamelCase, snake_case, keywords)
        words = question.lower().split()

        # Filter stopwords
        stopwords = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "must", "shall",
            "can", "need", "to", "of", "in", "for", "on", "with", "at",
            "by", "from", "as", "this", "that", "it", "and", "or", "but",
            "if", "how", "what", "where", "when", "why", "which", "who",
            "find", "show", "get", "all",
        }

        keywords = [w for w in words if len(w) > 2 and w not in stopwords]

        if not keywords:
            return []

        # Create patterns from top keywords
        patterns = []
        for kw in keywords[:3]:
            # Word boundary pattern
            patterns.append(f"\\b{kw}")

        return patterns

    def _generate_summary(
        self,
        question: str,
        results: list[ScoutResult],
        total_matches: int,
    ) -> str:
        """Generate human-readable summary of results.

        Args:
            question: Original question.
            results: Search results.
            total_matches: Total match count.

        Returns:
            Summary string with citations.
        """
        if not results:
            return f"No results found for: {question}"

        # Build citations
        citations = []
        for result in results[:5]:  # Top 5 files
            file_name = Path(result.file_path).name
            lines = [m.line for m in result.matches[:3]]
            lines_str = ", ".join(str(ln) for ln in lines)
            citations.append(f"[{file_name}:{lines_str}]")

        files_count = len(results)
        summary = (
            f"Found {total_matches} matches in {files_count} files. "
            f"Top results: {' '.join(citations)}"
        )

        return summary

    # =========================================================================
    # ADR-021 Phase 5: Deep-Scout Escalation
    # =========================================================================

    def _should_escalate(self) -> bool:
        """Determine if query should escalate to Pro model.

        Escalation happens when:
        1. Mode is DEEP (complex query), OR
        2. Recursion depth exceeds threshold (default: 2)

        Returns:
            True if should escalate to Pro.
        """
        # Always escalate complex queries to Pro
        if self._mode == ScoutMode.DEEP:
            return True

        # Escalate if depth is significant (approaching max)
        depth_threshold = max(1, self.budget.max_depth - 1)
        if self.budget.current_depth >= depth_threshold:
            return True

        return False

    def _handle_deep_query(self, question: str, search_path: str) -> ScoutReport:
        """Handle query via Pro model (Deep-Scout).

        Per ADR-021: Routes complex queries to Pro (port 2411) for
        reasoning, code generation, and synthesis.

        Args:
            question: The natural language question.
            search_path: Path being searched.

        Returns:
            ScoutReport with Pro-generated analysis.
        """
        # Log escalation event
        escalation = EscalationEvent(
            query=question,
            reason=f"mode={self._mode.value}, depth={self.budget.current_depth}",
            depth=self.budget.current_depth,
        )
        self.escalation_log.append(escalation)
        logger.info(
            f"Escalating to Pro: depth={self.budget.current_depth}, "
            f"mode={self._mode.value}, query={question[:50]}..."
        )

        # Check if we can still spawn
        if not self.budget.can_spawn():
            return ScoutReport(
                goal=question,
                results=[],
                summary=self.budget.on_budget_exhausted(),
            )

        # Try to call Pro model
        try:
            config = get_proxy_config("pro")
        except ConfigError as e:
            logger.error(f"Failed to get pro proxy config: {e}")
            # Fallback to light query
            return self._fallback_light_query(question, search_path)

        # Build deep-scout prompt
        prompt = self._build_deep_prompt(question, search_path)

        payload = {
            "prompt": prompt,
            "workdir": search_path,
        }

        try:
            with httpx.Client(timeout=self.timeout * 2) as client:  # Longer timeout for Pro
                response = client.post(
                    f"{config.base_url}/prompt",
                    json=payload,
                )

                if response.status_code != 200:
                    logger.warning(f"Pro proxy returned {response.status_code}")
                    return self._fallback_light_query(question, search_path)

                data = response.json()
                content = data.get("response", "")

                # Parse Pro response into ScoutReport
                return self._parse_deep_response(question, content)

        except httpx.TimeoutException:
            logger.warning("Pro proxy timeout")
            return self._fallback_light_query(question, search_path)
        except httpx.ConnectError:
            logger.warning("Pro proxy not available")
            return self._fallback_light_query(question, search_path)
        except Exception as e:
            logger.warning(f"Pro request failed: {e}")
            return self._fallback_light_query(question, search_path)

    def _build_deep_prompt(self, question: str, search_path: str) -> str:
        """Build prompt for Pro model deep analysis.

        Args:
            question: The natural language question.
            search_path: Path being searched.

        Returns:
            Formatted prompt for Pro.
        """
        budget_info = (
            f"depth={self.budget.current_depth}/{self.budget.max_depth}, "
            f"agents={self.budget.agents_spawned}/{self.budget.max_agents}"
        )

        return f"""You are a Recursive Investigator for codebase analysis.

TASK: {question}

SEARCH PATH: {search_path}

BUDGET STATUS: {budget_info}

RULES:
1. ALWAYS try ripgrep first (rg command)
2. Only write probe code if standard tools fail
3. Return citations in format [file:line]
4. You CANNOT modify source code - probes run in read-only sandbox

RESPONSE FORMAT:
Return JSON:
{{
  "summary": "Brief answer to the question",
  "files": [
    {{"path": "file/path.py", "lines": [10, 20, 30], "relevance": "Why this file matters"}}
  ],
  "citations": ["[file.py:10]", "[other.py:20]"]
}}
"""

    def _parse_deep_response(self, question: str, content: str) -> ScoutReport:
        """Parse Pro model response into ScoutReport.

        Args:
            question: Original question.
            content: Raw response from Pro.

        Returns:
            ScoutReport with parsed results.
        """
        try:
            # Extract JSON from response
            json_start = content.find("{")
            json_end = content.rfind("}") + 1

            if json_start >= 0 and json_end > json_start:
                json_str = content[json_start:json_end]
                data = json.loads(json_str)

                summary = data.get("summary", "Analysis complete")
                files = data.get("files", [])

                results = []
                for f in files:
                    path = f.get("path", "")
                    lines = f.get("lines", [])
                    relevance = f.get("relevance", "")

                    matches = [
                        ScoutMatch(line=ln, content=relevance, context=[])
                        for ln in lines
                    ]
                    results.append(ScoutResult(
                        file_path=path,
                        matches=matches,
                        metadata={"source": "deep-scout", "relevance": relevance},
                    ))

                # Append budget/escalation info to summary
                summary += f" [depth={self.budget.current_depth}, mode=DEEP]"

                return ScoutReport(
                    goal=question,
                    results=results,
                    summary=summary,
                )

        except json.JSONDecodeError:
            logger.debug("Failed to parse JSON from Pro response")

        # Return raw summary if JSON parsing fails
        return ScoutReport(
            goal=question,
            results=[],
            summary=content[:500] if content else "Deep analysis returned no results",
        )

    def _fallback_light_query(self, question: str, search_path: str) -> ScoutReport:
        """Fallback to light query when Pro is unavailable.

        Args:
            question: The natural language question.
            search_path: Path being searched.

        Returns:
            ScoutReport from light-mode query.
        """
        logger.info("Falling back to light query (Flash)")
        self._mode = ScoutMode.LIGHT

        # Execute grep-based search
        patterns = self._generate_patterns(question, search_path)
        if not patterns:
            return ScoutReport(
                goal=question,
                results=[],
                summary="Could not generate search patterns (fallback)"
            )

        all_matches: dict[str, list[ScoutMatch]] = {}

        for pattern in patterns:
            try:
                raw_results = self.grep_scout.search(pattern, search_path)

                for match in raw_results[:self.max_results_per_pattern]:
                    file_path = match["file"]
                    scout_match = ScoutMatch(
                        line=match["line"],
                        content=match["content"],
                        context=[],
                    )

                    if file_path not in all_matches:
                        all_matches[file_path] = []
                    all_matches[file_path].append(scout_match)

            except Exception as e:
                logger.warning(f"Fallback pattern search failed for '{pattern}': {e}")
                continue

        results = []
        for file_path, matches in all_matches.items():
            seen_lines = set()
            unique_matches = []
            for m in matches:
                if m.line not in seen_lines:
                    seen_lines.add(m.line)
                    unique_matches.append(m)

            results.append(ScoutResult(
                file_path=file_path,
                matches=unique_matches,
                metadata={"patterns_used": patterns, "source": "fallback-light"},
            ))

        results.sort(key=lambda r: len(r.matches), reverse=True)
        total_matches = sum(len(r.matches) for r in results)
        summary = self._generate_summary(question, results, total_matches)
        summary += " [fallback-mode]"

        return ScoutReport(
            goal=question,
            results=results,
            summary=summary,
        )

    def spawn_sub_scout(
        self,
        question: str,
        search_path: Optional[str] = None,
    ) -> Optional[ScoutReport]:
        """Spawn a sub-scout with child budget (ADR-021 recursion).

        Args:
            question: Query for sub-scout.
            search_path: Optional subdirectory to search.

        Returns:
            ScoutReport from sub-scout, or None if budget exhausted.
        """
        if not self.budget.can_spawn():
            logger.warning(
                f"Cannot spawn sub-scout: budget exhausted "
                f"(depth={self.budget.current_depth}, "
                f"agents={self.budget.agents_spawned})"
            )
            return None

        child_budget = self.budget.spawn_child()
        sub_scout = ScoutAgent(
            working_dir=str(self.working_dir),
            timeout=self.timeout,
            max_results_per_pattern=self.max_results_per_pattern,
            config=self.config,
            budget=child_budget,
        )

        logger.info(
            f"Spawning sub-scout: depth={child_budget.current_depth}, "
            f"query={question[:50]}..."
        )

        return sub_scout.query(question, search_path)
