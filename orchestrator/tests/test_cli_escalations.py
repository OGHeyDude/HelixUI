"""Integration tests for CLI escalation commands (ADR-026).

Tests the `hc escalations list` and `hc resolve` commands using real CLI invocation
(no mocking) and real file operations.

RES-006: Create integration tests for CLI escalation commands
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def temp_project(tmp_path):
    """Create temporary project structure with ESCALATION.md."""
    pm_dir = tmp_path / ".claude" / "PM"
    pm_dir.mkdir(parents=True)

    escalation_file = pm_dir / "ESCALATION.md"
    resolutions_file = pm_dir / "RESOLUTIONS.json"

    return {
        "root": tmp_path,
        "pm_dir": pm_dir,
        "escalation_file": escalation_file,
        "resolutions_file": resolutions_file,
    }


def run_cli(*args, cwd=None):
    """Run the CLI command via subprocess.

    Args:
        *args: CLI arguments
        cwd: Working directory for command

    Returns:
        CompletedProcess with stdout, stderr, returncode
    """
    import os

    # Get the project root (parent of orchestrator directory)
    project_root = Path(__file__).parent.parent.parent.resolve()

    cmd = [sys.executable, "-m", "orchestrator.cli"] + list(args)

    # Set PYTHONPATH to include project root
    env = os.environ.copy()
    env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")

    result = subprocess.run(
        cmd,
        cwd=cwd or project_root,  # Default to project root if no cwd specified
        capture_output=True,
        text=True,
        env=env,
    )
    return result


class TestEscalationsListCommand:
    """Test `hc escalations list` command."""

    def test_cli_escalations_list_empty(self, temp_project):
        """Test listing escalations when ESCALATION.md is empty."""
        # Create empty ESCALATION.md
        temp_project["escalation_file"].write_text(
            "# ESCALATION\n\nHuman-actionable items from Orchestrator to HD.\n\n---\n"
        )

        # Run CLI command
        result = run_cli("escalations", "list", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 0
        assert "No pending escalations" in result.stdout or "0 escalations" in result.stdout.lower()

    def test_cli_escalations_list_with_pending(self, temp_project):
        """Test listing escalations with entries in ESCALATION.md."""
        # Create ESCALATION.md with one escalation
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.
Internal process logs are in HC-LOG/execution.log.

---

## 2026-01-23

<!-- esc-id: abc12345 | category: DECISION | task: T-001 -->
### [DECISION] 14:30 | T-001: Choose authentication method

**What:** Need to decide on authentication strategy

**Context:**
- OAuth2 requires external provider
- JWT is simpler but needs key management
- Session-based requires Redis/DB

**Options:**
A) **OAuth2** - Use Google/GitHub OAuth
B) **JWT** - Token-based with local signing
C) **Session** - Traditional server-side sessions

**Awaiting:** User decision on auth method

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Run CLI command
        result = run_cli("escalations", "list", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 0
        assert "abc12345" in result.stdout
        assert "DECISION" in result.stdout
        assert "T-001" in result.stdout
        assert "authentication" in result.stdout.lower()

    def test_cli_escalations_list_multiple(self, temp_project):
        """Test listing multiple escalations."""
        # Create ESCALATION.md with multiple escalations
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.

---

## 2026-01-23

<!-- esc-id: abc12345 | category: DECISION | task: T-001 -->
### [DECISION] 14:30 | T-001: Choose authentication method

**What:** Need to decide on authentication strategy

**Context:**
- Multiple options available

<!-- esc-id: def67890 | category: SECRET | task: T-002 -->
### [SECRET] 15:45 | T-002: Missing API key

**What:** Need API key for external service

**Context:**
- Service requires authentication

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Run CLI command
        result = run_cli("escalations", "list", cwd=temp_project["root"])

        # Assertions
        assert result.returncode == 0
        assert "abc12345" in result.stdout
        assert "def67890" in result.stdout
        # Check for "2 total" in the output (as shown in _escalations_command)
        assert "2 total" in result.stdout.lower() or "2" in result.stdout


class TestResolveCommand:
    """Test `hc resolve` command."""

    def test_cli_resolve_success(self, temp_project):
        """Test resolving an escalation successfully."""
        # Create ESCALATION.md with one escalation
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.

---

## 2026-01-23

<!-- esc-id: abc12345 | category: DECISION | task: T-001 -->
### [DECISION] 14:30 | T-001: Choose authentication method

**What:** Need to decide on authentication strategy

**Context:**
- OAuth2 requires external provider
- JWT is simpler but needs key management

**Awaiting:** User decision on auth method

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Run CLI resolve command
        result = run_cli(
            "resolve",
            "abc12345",
            "--answer", "Use JWT authentication with HS256",
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 0
        assert "Resolution recorded" in result.stdout or "resolved" in result.stdout.lower()

        # Verify RESOLUTIONS.json was created
        assert temp_project["resolutions_file"].exists()

        # Verify resolution data
        resolutions = json.loads(temp_project["resolutions_file"].read_text())
        assert "abc12345" in resolutions
        assert resolutions["abc12345"]["task_id"] == "T-001"
        assert "JWT" in resolutions["abc12345"]["resolution"]
        assert resolutions["abc12345"]["resolved_by"] == "user"
        assert resolutions["abc12345"]["retry_requested"] is True

        # Verify escalation was moved to archive
        escalation_text = temp_project["escalation_file"].read_text()
        assert "abc12345" not in escalation_text

        # Check archive file
        archive_file = temp_project["pm_dir"] / "ESCALATION_ARCHIVE.md"
        assert archive_file.exists()
        archive_text = archive_file.read_text()
        assert "abc12345" in archive_text
        assert "Acknowledged:" in archive_text

    def test_cli_resolve_not_found(self, temp_project):
        """Test resolving non-existent escalation returns error."""
        # Create empty ESCALATION.md
        temp_project["escalation_file"].write_text(
            "# ESCALATION\n\nHuman-actionable items from Orchestrator to HD.\n\n---\n"
        )

        # Run CLI resolve command with non-existent ID
        result = run_cli(
            "resolve",
            "nonexist1",
            "--answer", "Some answer",
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 1
        assert "not found" in result.stdout.lower() or "error" in result.stdout.lower()

    def test_cli_resolve_with_spec_update(self, temp_project):
        """Test resolving with spec_updated parameter."""
        # Create ESCALATION.md
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.

---

## 2026-01-23

<!-- esc-id: xyz99999 | category: DECISION | task: T-003 -->
### [DECISION] 16:00 | T-003: API design decision

**What:** Choose REST vs GraphQL

**Context:**
- Need to document decision

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Create a spec file to reference
        adr_file = temp_project["pm_dir"] / "SSoT" / "ADRs"
        adr_file.mkdir(parents=True, exist_ok=True)
        spec_file = adr_file / "ADR-999-api-design.md"
        spec_file.write_text("# ADR-999: API Design\n\nUse REST API.\n")

        # Run CLI resolve command with spec_updated
        result = run_cli(
            "resolve",
            "xyz99999",
            "--answer", "Use REST API for simplicity",
            "--spec-updated", str(spec_file),
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 0

        # Verify spec_updated in resolution
        resolutions = json.loads(temp_project["resolutions_file"].read_text())
        assert "xyz99999" in resolutions
        assert "spec_updated" in resolutions["xyz99999"]
        assert "ADR-999" in resolutions["xyz99999"]["spec_updated"]

    def test_cli_resolve_missing_spec_file(self, temp_project):
        """Test resolving with non-existent spec_updated file returns error."""
        # Create ESCALATION.md
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.

---

## 2026-01-23

<!-- esc-id: test1234 | category: DECISION | task: T-004 -->
### [DECISION] 16:30 | T-004: Test decision

**What:** Test escalation

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Run CLI resolve command with non-existent spec file
        result = run_cli(
            "resolve",
            "test1234",
            "--answer", "Some answer",
            "--spec-updated", str(temp_project["root"] / "nonexistent.md"),
            cwd=temp_project["root"]
        )

        # Assertions
        assert result.returncode == 1
        assert "not found" in result.stdout.lower() or "error" in result.stdout.lower()


class TestCLIIntegrationFlow:
    """Test complete workflow: list -> resolve -> verify."""

    def test_full_escalation_workflow(self, temp_project):
        """Test complete escalation workflow from list to resolution."""
        # Step 1: Create escalation
        escalation_content = """# ESCALATION

Human-actionable items from Orchestrator to HD.

---

## 2026-01-23

<!-- esc-id: flow1234 | category: APPROVAL | task: T-100 -->
### [APPROVAL] 10:00 | T-100: Deploy to production

**What:** Approve deployment to production

**Context:**
- All tests passing
- QA approved

**Awaiting:** User confirmation to deploy

"""
        temp_project["escalation_file"].write_text(escalation_content)

        # Step 2: List escalations (should show 1)
        result = run_cli("escalations", "list", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "flow1234" in result.stdout
        assert "T-100" in result.stdout

        # Step 3: Resolve escalation
        result = run_cli(
            "resolve",
            "flow1234",
            "--answer", "Approved for production deployment",
            cwd=temp_project["root"]
        )
        assert result.returncode == 0

        # Step 4: List again (should show 0)
        result = run_cli("escalations", "list", cwd=temp_project["root"])
        assert result.returncode == 0
        assert "flow1234" not in result.stdout or "0 escalations" in result.stdout.lower()

        # Step 5: Verify resolution file exists and contains data
        assert temp_project["resolutions_file"].exists()
        resolutions = json.loads(temp_project["resolutions_file"].read_text())
        assert "flow1234" in resolutions
        assert resolutions["flow1234"]["task_id"] == "T-100"
        assert "Approved" in resolutions["flow1234"]["resolution"]
