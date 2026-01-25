"""
Pre-execution Planning Stage Engine.

This module implements the planning stage that invokes an LLM to analyze tasks
for ambiguity and flag them in the queue before execution begins.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests


@dataclass
class AmbiguityFlag:
    """A specific ambiguity issue found in a task."""
    flag_type: str
    description: str
    suggestion: str


@dataclass
class AmbiguityResult:
    """Result of an ambiguity check on a task."""
    task_id: str
    is_ambiguous: bool
    confidence: float
    flags: list[AmbiguityFlag]
    recommendation: str  # PROCEED, CLARIFY, or BLOCK
    raw_response: Optional[str] = None


def load_prompt_template() -> str:
    """Load the ambiguity check prompt template."""
    # New SSoT location: .claude/prompts/planning/ambiguity-check.md
    # Navigate from orchestrator/planning/ -> orchestrator/ -> project_root/ -> .claude/
    # Note: filename changed from ambiguity_check to ambiguity-check
    template_path = Path(__file__).parent.parent.parent / ".claude" / "prompts" / "planning" / "ambiguity-check.md"
    return template_path.read_text()


def render_prompt(template: str, task: dict) -> str:
    """Render the prompt template with task values."""
    prompt = template
    prompt = prompt.replace("{{ task_id }}", task.get("id", ""))
    prompt = prompt.replace("{{ description }}", task.get("description", ""))
    prompt = prompt.replace("{{ files }}", ", ".join(task.get("files", [])))
    prompt = prompt.replace("{{ northstar_goal }}", task.get("northstar_goal", ""))
    return prompt


def invoke_llm(prompt: str, proxy_port: int = 2413) -> str:
    """
    Invoke the LLM proxy to analyze the task.

    Args:
        prompt: The rendered prompt to send
        proxy_port: Port for the HC proxy (default: 2413 for flash-light)

    Returns:
        The LLM response text
    """
    url = f"http://localhost:{proxy_port}/prompt"
    payload = {
        "prompt": prompt,
        "workdir": os.getcwd()
    }

    try:
        response = requests.post(url, json=payload, timeout=60)
        response.raise_for_status()
        return response.text
    except requests.RequestException as e:
        raise RuntimeError(f"LLM invocation failed: {e}")


def parse_llm_response(response: str, task_id: str) -> AmbiguityResult:
    """
    Parse the LLM response into an AmbiguityResult.

    Args:
        response: Raw LLM response text
        task_id: The task ID being analyzed

    Returns:
        Parsed AmbiguityResult
    """
    # Extract JSON from response (may be wrapped in markdown code blocks)
    json_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", response, re.DOTALL)
    if json_match:
        json_str = json_match.group(1)
    else:
        # Try to find raw JSON
        json_match = re.search(r"\{[^{}]*\"is_ambiguous\"[^{}]*\}", response, re.DOTALL)
        if json_match:
            json_str = json_match.group(0)
        else:
            # Default to PROCEED if parsing fails
            return AmbiguityResult(
                task_id=task_id,
                is_ambiguous=False,
                confidence=0.5,
                flags=[],
                recommendation="PROCEED",
                raw_response=response
            )

    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        return AmbiguityResult(
            task_id=task_id,
            is_ambiguous=False,
            confidence=0.5,
            flags=[],
            recommendation="PROCEED",
            raw_response=response
        )

    flags = [
        AmbiguityFlag(
            flag_type=f.get("type", "unknown"),
            description=f.get("description", ""),
            suggestion=f.get("suggestion", "")
        )
        for f in data.get("flags", [])
    ]

    return AmbiguityResult(
        task_id=task_id,
        is_ambiguous=data.get("is_ambiguous", False),
        confidence=data.get("confidence", 0.5),
        flags=flags,
        recommendation=data.get("recommendation", "PROCEED"),
        raw_response=response
    )


def check_task_ambiguity(task: dict, proxy_port: int = 2413) -> AmbiguityResult:
    """
    Check a single task for ambiguity.

    Args:
        task: Task dictionary from queue.json
        proxy_port: LLM proxy port

    Returns:
        AmbiguityResult for the task
    """
    template = load_prompt_template()
    prompt = render_prompt(template, task)
    response = invoke_llm(prompt, proxy_port)
    return parse_llm_response(response, task.get("id", "unknown"))


def flag_task_in_queue(queue_path: Path, task_id: str, result: AmbiguityResult) -> None:
    """
    Update a task's status in the queue based on ambiguity check result.

    Args:
        queue_path: Path to queue.json
        task_id: ID of the task to flag
        result: The ambiguity check result
    """
    queue_data = json.loads(queue_path.read_text())

    for task in queue_data.get("tasks", []):
        if task.get("id") == task_id:
            # Add ambiguity metadata
            task["ambiguity_check"] = {
                "is_ambiguous": result.is_ambiguous,
                "confidence": result.confidence,
                "recommendation": result.recommendation,
                "flags": [
                    {
                        "type": f.flag_type,
                        "description": f.description,
                        "suggestion": f.suggestion
                    }
                    for f in result.flags
                ]
            }

            # Update status if recommendation is BLOCK
            if result.recommendation == "BLOCK":
                task["status"] = "blocked"
                task["block_reason"] = "Ambiguity check failed"
            break

    queue_path.write_text(json.dumps(queue_data, indent=2))


def run_planning_stage(
    queue_path: Path,
    proxy_port: int = 2413,
    skip_complete: bool = True
) -> list[AmbiguityResult]:
    """
    Run the pre-execution planning stage on all tasks in the queue.

    Args:
        queue_path: Path to queue.json
        proxy_port: LLM proxy port
        skip_complete: Skip tasks that are already complete

    Returns:
        List of AmbiguityResults for all checked tasks
    """
    queue_data = json.loads(queue_path.read_text())
    results = []

    for task in queue_data.get("tasks", []):
        task_id = task.get("id", "unknown")
        status = task.get("status", "")

        # Skip completed or cancelled tasks
        if skip_complete and status in ("complete", "cancelled"):
            continue

        # Skip tasks that already have an ambiguity check
        if "ambiguity_check" in task:
            continue

        try:
            result = check_task_ambiguity(task, proxy_port)
            flag_task_in_queue(queue_path, task_id, result)
            results.append(result)
        except Exception as e:
            # Log error but continue with other tasks
            results.append(AmbiguityResult(
                task_id=task_id,
                is_ambiguous=False,
                confidence=0.0,
                flags=[],
                recommendation="PROCEED",
                raw_response=f"Error: {e}"
            ))

    return results
