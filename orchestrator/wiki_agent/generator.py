"""Wiki update generator using Flash model for diff-mode edits.

Generates minimal wiki page edits based on task completion context.
Uses HC-Flash proxy (port 2412) for fast, deterministic diff generation.

Per ADR-009: Uses diff-mode prompts to prevent model hallucination.
The agent proposes MINIMAL edits, not full rewrites.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class WikiUpdate:
    """Represents a proposed wiki page update.

    Attributes:
        page_path: Path to the wiki page to update.
        old_text: The original text to be replaced.
        new_text: The replacement text.
        section: Which section of the page this affects.
        description: Human-readable description of the change.
        archetype: Page archetype (architecture, recipe, reference, concept).
        requires_review: Whether this update requires HD review.
    """

    page_path: str
    old_text: str
    new_text: str
    section: str = ""
    description: str = ""
    archetype: str = "reference"
    requires_review: bool = False

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "page_path": self.page_path,
            "old_text": self.old_text,
            "new_text": self.new_text,
            "section": self.section,
            "description": self.description,
            "archetype": self.archetype,
            "requires_review": self.requires_review,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "WikiUpdate":
        """Create WikiUpdate from dictionary."""
        return cls(
            page_path=data["page_path"],
            old_text=data["old_text"],
            new_text=data["new_text"],
            section=data.get("section", ""),
            description=data.get("description", ""),
            archetype=data.get("archetype", "reference"),
            requires_review=data.get("requires_review", False),
        )


@dataclass
class GeneratorResult:
    """Result of wiki update generation.

    Attributes:
        success: Whether generation succeeded.
        updates: List of proposed wiki updates.
        error: Error message if failed.
        model_latency_ms: Response time from Flash model.
    """

    success: bool
    updates: list[WikiUpdate] = field(default_factory=list)
    error: Optional[str] = None
    model_latency_ms: int = 0


class WikiUpdateGenerator:
    """Generates wiki updates using HC-Flash model.

    Uses diff-mode prompts to generate minimal, targeted edits.
    Per ADR-009: Proposes specific edits, not full rewrites.

    Example:
        generator = WikiUpdateGenerator()
        result = generator.generate(
            task_description="Add retry logic to TDD cycle",
            files_changed=["orchestrator/tdd_cycle.py"],
            pages=["wiki/architecture/workflow-loop/components/tdd-runner.md"],
        )
        if result.success:
            for update in result.updates:
                print(f"Update: {update.page_path}")
    """

    # HC-Flash proxy endpoint
    FLASH_URL = "http://localhost:2412/prompt"
    DEFAULT_TIMEOUT = 30.0

    # Archetype rules per ADR-016
    # architecture and concept require human review
    REVIEW_REQUIRED_ARCHETYPES = {"architecture", "concept"}

    def __init__(
        self,
        project_root: Optional[Path] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        """Initialize the generator.

        Args:
            project_root: Path to project root. Defaults to current directory.
            timeout: Request timeout in seconds.
        """
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.timeout = timeout

    def generate(
        self,
        task_id: str,
        task_description: str,
        files_changed: list[str],
        pages: list[str],
        code_summary: Optional[str] = None,
    ) -> GeneratorResult:
        """Generate wiki updates for the given pages.

        Args:
            task_id: Unique task identifier.
            task_description: Description of the completed task.
            files_changed: List of files modified by the task.
            pages: List of wiki page paths to potentially update.
            code_summary: Optional summary of code changes.

        Returns:
            GeneratorResult with proposed updates.
        """
        updates = []

        for page_path in pages:
            try:
                update = self._generate_page_update(
                    task_id=task_id,
                    task_description=task_description,
                    files_changed=files_changed,
                    page_path=page_path,
                    code_summary=code_summary,
                )
                if update:
                    updates.append(update)
            except Exception as e:
                logger.warning(f"Failed to generate update for {page_path}: {e}")
                # Continue with other pages, don't fail entirely

        return GeneratorResult(
            success=True,
            updates=updates,
            model_latency_ms=0,  # Set by _call_flash
        )

    def _generate_page_update(
        self,
        task_id: str,
        task_description: str,
        files_changed: list[str],
        page_path: str,
        code_summary: Optional[str] = None,
    ) -> Optional[WikiUpdate]:
        """Generate update for a single wiki page.

        Args:
            task_id: Task identifier.
            task_description: Task description.
            files_changed: Files changed by task.
            page_path: Path to wiki page.
            code_summary: Optional code summary.

        Returns:
            WikiUpdate if update is needed, None otherwise.
        """
        # Read current page content
        full_path = self.project_root / page_path
        if not full_path.exists():
            logger.warning(f"Wiki page not found: {page_path}")
            return None

        try:
            page_content = full_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to read wiki page {page_path}: {e}")
            return None

        # Extract archetype from page header
        archetype = self._extract_archetype(page_content)

        # Build diff-mode prompt per ADR-009
        prompt = self._build_diff_prompt(
            task_id=task_id,
            task_description=task_description,
            files_changed=files_changed,
            page_path=page_path,
            page_content=page_content,
            code_summary=code_summary,
        )

        # Call Flash model
        response = self._call_flash(prompt)
        if not response:
            return None

        # Parse the diff response
        update = self._parse_diff_response(
            response=response,
            page_path=page_path,
            archetype=archetype,
        )

        return update

    def _build_diff_prompt(
        self,
        task_id: str,
        task_description: str,
        files_changed: list[str],
        page_path: str,
        page_content: str,
        code_summary: Optional[str] = None,
    ) -> str:
        """Build the diff-mode prompt per ADR-009.

        Critical: Asks for MINIMAL edits, not rewrites.
        """
        files_str = "\n".join(f"- {f}" for f in files_changed)
        code_section = f"\n\nCode summary:\n{code_summary}" if code_summary else ""

        # Truncate page content if too long (keep first 3000 chars for context)
        if len(page_content) > 3000:
            page_content = page_content[:3000] + "\n...[truncated]..."

        prompt = f"""You are a documentation assistant. Given a completed task, propose a MINIMAL edit to update the wiki page.

TASK COMPLETED:
- ID: {task_id}
- Description: {task_description}
- Files changed:
{files_str}{code_section}

WIKI PAGE TO UPDATE: {page_path}

CURRENT CONTENT:
```markdown
{page_content}
```

INSTRUCTIONS:
1. Analyze what documentation change is needed based on the task.
2. If NO change is needed (task doesn't affect this page), respond with: NO_UPDATE_NEEDED
3. If a change is needed, propose a MINIMAL edit using this format:

<section>Name of section being edited</section>
<description>Brief description of the change</description>
<old>
The exact text to replace (copy precisely from the page)
</old>
<new>
The replacement text with your update
</new>

RULES:
- Propose ONLY additive or corrective changes, not rewrites
- Keep changes minimal - target a specific section
- Preserve existing formatting and style
- Do not add content that isn't directly related to the task
- If the task doesn't affect this page's content, say NO_UPDATE_NEEDED
"""
        return prompt

    def _call_flash(self, prompt: str) -> Optional[str]:
        """Call HC-Flash proxy for update generation.

        Args:
            prompt: The diff-mode prompt.

        Returns:
            Model response text, or None if failed.
        """
        payload = {
            "prompt": prompt,
            "workdir": "/tmp",  # Isolated workspace
        }

        try:
            import time
            start = time.time()

            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(self.FLASH_URL, json=payload)

            latency_ms = int((time.time() - start) * 1000)
            logger.info(f"Flash model response in {latency_ms}ms")

            if response.status_code == 200:
                data = response.json()
                return data.get("response", "")
            else:
                logger.error(f"Flash proxy error: HTTP {response.status_code}")
                return None

        except httpx.ConnectError:
            logger.error("Cannot connect to HC-Flash proxy at port 2412")
            return None
        except httpx.TimeoutException:
            logger.error("Flash proxy request timeout")
            return None
        except Exception as e:
            logger.error(f"Flash proxy request failed: {e}")
            return None

    def _parse_diff_response(
        self,
        response: str,
        page_path: str,
        archetype: str,
    ) -> Optional[WikiUpdate]:
        """Parse the diff response from Flash model.

        Args:
            response: Raw model response.
            page_path: Path to wiki page.
            archetype: Page archetype.

        Returns:
            WikiUpdate if valid diff found, None otherwise.
        """
        # Check for no-update signal
        if "NO_UPDATE_NEEDED" in response:
            logger.info(f"No update needed for {page_path}")
            return None

        # Extract diff components
        section_match = re.search(r"<section>(.*?)</section>", response, re.DOTALL)
        desc_match = re.search(r"<description>(.*?)</description>", response, re.DOTALL)
        old_match = re.search(r"<old>(.*?)</old>", response, re.DOTALL)
        new_match = re.search(r"<new>(.*?)</new>", response, re.DOTALL)

        if not old_match or not new_match:
            logger.warning(f"Could not parse diff response for {page_path}")
            return None

        old_text = old_match.group(1).strip()
        new_text = new_match.group(1).strip()

        # Validate: old and new must be different
        if old_text == new_text:
            logger.info(f"No actual change proposed for {page_path}")
            return None

        section = section_match.group(1).strip() if section_match else ""
        description = desc_match.group(1).strip() if desc_match else "Wiki update"

        # Determine if review is required per ADR-016
        requires_review = archetype in self.REVIEW_REQUIRED_ARCHETYPES

        return WikiUpdate(
            page_path=page_path,
            old_text=old_text,
            new_text=new_text,
            section=section,
            description=description,
            archetype=archetype,
            requires_review=requires_review,
        )

    def _extract_archetype(self, page_content: str) -> str:
        """Extract archetype from wiki page YAML header.

        Args:
            page_content: Full page content.

        Returns:
            Archetype string, defaults to "reference".
        """
        # Match YAML header
        yaml_match = re.match(r"^---\n(.*?)\n---", page_content, re.DOTALL)
        if yaml_match:
            header = yaml_match.group(1)
            archetype_match = re.search(r"archetype:\s*(\w+)", header)
            if archetype_match:
                return archetype_match.group(1).lower()

        # Default to reference (auto-update allowed)
        return "reference"


def generate_wiki_updates(
    task_id: str,
    task_description: str,
    files_changed: list[str],
    pages: list[str],
    project_root: Optional[Path] = None,
) -> GeneratorResult:
    """Module-level function for wiki update generation.

    Convenience wrapper around WikiUpdateGenerator.

    Args:
        task_id: Task identifier.
        task_description: Task description.
        files_changed: Files modified by task.
        pages: Wiki pages to update.
        project_root: Project root path.

    Returns:
        GeneratorResult with proposed updates.
    """
    generator = WikiUpdateGenerator(project_root=project_root)
    return generator.generate(
        task_id=task_id,
        task_description=task_description,
        files_changed=files_changed,
        pages=pages,
    )
