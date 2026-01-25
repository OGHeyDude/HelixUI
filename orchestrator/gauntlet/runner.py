"""Gauntlet Runner: Executes bounded adversarial refinement loops.

Per ADR-002: 3-5 turn loop where Critic (Pro) stress-tests and
Writer (Opus) defends artifacts with evidence-based responses.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class GauntletStatus(str, Enum):
    """Outcome of a gauntlet run."""
    APPROVED = "approved"           # Critic approved the artifact
    CONTESTED_PASS = "contested_pass"  # Writer defended successfully
    MAX_ITERATIONS = "max_iterations"  # Hit iteration limit
    ESCALATED = "escalated"         # Needs user decision
    ERROR = "error"                 # Runtime error


@dataclass
class GauntletConfig:
    """Configuration for a gauntlet run."""
    session_path: Path              # Path to think-tank session
    artifact_path: Path             # Path to artifact being refined
    max_iterations: int = 5         # Max critic/writer turns
    templates_dir: Path = field(default_factory=lambda: Path(".claude/templates/template-prompts/think-tank"))

    # Proxy endpoints
    writer_port: int = 2410         # HC-Opus (Claude)
    critic_port: int = 2411         # HC-Pro (Gemini Pro)
    arbiter_port: int = 2412        # HC-Flash (Gemini Flash)


@dataclass
class GauntletResult:
    """Result of a gauntlet run."""
    status: GauntletStatus
    iterations: int
    final_artifact_path: Path
    critique_history: list[dict] = field(default_factory=list)
    writer_responses: list[dict] = field(default_factory=list)
    arbiter_rulings: list[dict] = field(default_factory=list)
    error: Optional[str] = None


class GauntletRunner:
    """Executes the gauntlet loop pattern."""

    def __init__(self, config: GauntletConfig, workdir: Optional[Path] = None):
        self.config = config
        self.workdir = workdir or Path.cwd()
        self._templates: dict[str, str] = {}

    def _load_template(self, name: str) -> str:
        """Load a gauntlet template file."""
        if name not in self._templates:
            template_path = self.config.templates_dir / f"gauntlet_{name}.md"
            if not template_path.exists():
                raise FileNotFoundError(f"Template not found: {template_path}")
            self._templates[name] = template_path.read_text()
        return self._templates[name]

    def _render_template(self, name: str, variables: dict) -> str:
        """Render a template with variables."""
        template = self._load_template(name)
        for key, value in variables.items():
            template = template.replace(f"{{{{{key}}}}}", str(value))
        return template

    def _call_proxy(self, port: int, prompt: str) -> dict:
        """Call an HC proxy and return parsed response."""
        try:
            result = subprocess.run(
                [
                    "curl", "-s", "-X", "POST",
                    f"http://localhost:{port}/prompt",
                    "-H", "Content-Type: application/json",
                    "-d", json.dumps({"prompt": prompt, "workdir": str(self.workdir)})
                ],
                capture_output=True,
                text=True,
                timeout=300  # 5 min timeout
            )
            if result.returncode != 0:
                return {"error": f"curl failed: {result.stderr}"}

            response = json.loads(result.stdout)
            return {"response": response.get("response", result.stdout), "raw": response}
        except subprocess.TimeoutExpired:
            return {"error": "Proxy call timed out"}
        except json.JSONDecodeError:
            return {"response": result.stdout, "raw": result.stdout}
        except Exception as e:
            return {"error": str(e)}

    def _parse_critic_response(self, response: str) -> dict:
        """Parse critic's YAML response."""
        # Simple extraction - look for status in response
        if "status: APPROVED" in response:
            return {"status": "APPROVED", "issues": []}
        elif "status: BLOCKING_ISSUES" in response:
            return {"status": "BLOCKING_ISSUES", "raw": response}
        return {"status": "UNKNOWN", "raw": response}

    def _parse_writer_response(self, response: str) -> dict:
        """Parse writer's YAML response."""
        if "final_status: REVISION_COMPLETE" in response:
            return {"status": "REVISION_COMPLETE", "raw": response}
        elif "status: RESPONDING" in response:
            return {"status": "RESPONDING", "raw": response}
        return {"status": "UNKNOWN", "raw": response}

    def run(self) -> GauntletResult:
        """Execute the gauntlet loop."""
        critiques: list[dict] = []
        writer_responses: list[dict] = []
        arbiter_rulings: list[dict] = []

        for iteration in range(1, self.config.max_iterations + 1):
            # Step 1: Critic reviews artifact
            critic_prompt = self._render_template("critic", {
                "SESSION_PATH": str(self.config.session_path),
                "ARTIFACT_PATH": str(self.config.artifact_path),
                "ITERATION": str(iteration),
                "PREVIOUS_RESPONSES": json.dumps(writer_responses[-1]) if writer_responses else "None"
            })

            critic_result = self._call_proxy(self.config.critic_port, critic_prompt)
            if "error" in critic_result:
                return GauntletResult(
                    status=GauntletStatus.ERROR,
                    iterations=iteration,
                    final_artifact_path=self.config.artifact_path,
                    critique_history=critiques,
                    error=critic_result["error"]
                )

            critique = self._parse_critic_response(critic_result.get("response", ""))
            critiques.append({"iteration": iteration, **critique})

            # Check if approved
            if critique.get("status") == "APPROVED":
                return GauntletResult(
                    status=GauntletStatus.APPROVED,
                    iterations=iteration,
                    final_artifact_path=self.config.artifact_path,
                    critique_history=critiques,
                    writer_responses=writer_responses
                )

            # Step 2: Writer responds to critique
            writer_prompt = self._render_template("writer", {
                "SESSION_PATH": str(self.config.session_path),
                "ARTIFACT_PATH": str(self.config.artifact_path),
                "ITERATION": str(iteration),
                "CRITIQUE_INPUT": critic_result.get("response", "")
            })

            writer_result = self._call_proxy(self.config.writer_port, writer_prompt)
            if "error" in writer_result:
                return GauntletResult(
                    status=GauntletStatus.ERROR,
                    iterations=iteration,
                    final_artifact_path=self.config.artifact_path,
                    critique_history=critiques,
                    writer_responses=writer_responses,
                    error=writer_result["error"]
                )

            writer_resp = self._parse_writer_response(writer_result.get("response", ""))
            writer_responses.append({"iteration": iteration, **writer_resp})

            # Check if writer completed revisions
            if writer_resp.get("status") == "REVISION_COMPLETE":
                # One more critic pass to verify
                continue

        # Max iterations reached - check final state
        if critiques and critiques[-1].get("status") == "APPROVED":
            return GauntletResult(
                status=GauntletStatus.APPROVED,
                iterations=self.config.max_iterations,
                final_artifact_path=self.config.artifact_path,
                critique_history=critiques,
                writer_responses=writer_responses
            )

        # If we have contested issues, may need arbiter
        return GauntletResult(
            status=GauntletStatus.MAX_ITERATIONS,
            iterations=self.config.max_iterations,
            final_artifact_path=self.config.artifact_path,
            critique_history=critiques,
            writer_responses=writer_responses,
            arbiter_rulings=arbiter_rulings
        )


def run_gauntlet(
    session_path: str | Path,
    artifact_path: str | Path,
    max_iterations: int = 5,
    workdir: Optional[str | Path] = None,
) -> GauntletResult:
    """Convenience function to run a gauntlet loop.

    Args:
        session_path: Path to think-tank session directory
        artifact_path: Path to artifact being refined
        max_iterations: Maximum critic/writer turns (default 5)
        workdir: Working directory for proxy calls

    Returns:
        GauntletResult with outcome and history
    """
    config = GauntletConfig(
        session_path=Path(session_path),
        artifact_path=Path(artifact_path),
        max_iterations=max_iterations,
    )
    runner = GauntletRunner(config, workdir=Path(workdir) if workdir else None)
    return runner.run()
