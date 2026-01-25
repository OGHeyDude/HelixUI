"""Tests for ADR-007 Phase 2b: ROADMAP sync on phase completion.

These tests verify the complete flow WITHOUT mocks:
1. Phase created in ROADMAP when activated in NORTHSTAR
2. Phase status updates to "complete" when all tasks finish
3. Dependent phases become active when dependencies complete
4. Changelog entries are created

Uses real files (no mocks) per test requirements.
"""

import json
import pytest
from pathlib import Path

from orchestrator.memory_agent import MemoryAgent, add_phase_to_roadmap, get_next_active_phases
from orchestrator.execution import (
    _get_phase_id_from_queue,
    _update_roadmap_on_phase_complete,
)


class TestGetPhaseIdFromQueue:
    """Tests for extracting phase_id from queue.json."""

    def test_extracts_phase_id_from_meta(self, tmp_path):
        """Extract phase ID from queue.json meta.phase field."""
        queue_file = tmp_path / "queue.json"
        queue_file.write_text(json.dumps({
            "meta": {
                "phase": "PHASE-011",
                "title": "Planning Loops",
                "created": "2026-01-24",
                "source": "ADRs/ADR-006.md"
            },
            "tasks": [
                {"id": "PHASE-011-001", "description": "Test task", "status": "complete"}
            ]
        }))

        phase_id = _get_phase_id_from_queue(str(queue_file))
        assert phase_id == "PHASE-011"

    def test_returns_none_for_missing_meta(self, tmp_path):
        """Return None when queue.json has no meta section."""
        queue_file = tmp_path / "queue.json"
        queue_file.write_text(json.dumps({
            "tasks": [{"id": "TASK-001"}]
        }))

        phase_id = _get_phase_id_from_queue(str(queue_file))
        assert phase_id is None

    def test_returns_none_for_missing_phase(self, tmp_path):
        """Return None when meta exists but phase field is missing."""
        queue_file = tmp_path / "queue.json"
        queue_file.write_text(json.dumps({
            "meta": {"title": "Some Title"},
            "tasks": []
        }))

        phase_id = _get_phase_id_from_queue(str(queue_file))
        assert phase_id is None

    def test_returns_none_for_missing_file(self, tmp_path):
        """Return None when queue.json doesn't exist."""
        phase_id = _get_phase_id_from_queue(str(tmp_path / "nonexistent.json"))
        assert phase_id is None

    def test_returns_none_for_invalid_json(self, tmp_path):
        """Return None when queue.json is not valid JSON."""
        queue_file = tmp_path / "queue.json"
        queue_file.write_text("not valid json {{{")

        phase_id = _get_phase_id_from_queue(str(queue_file))
        assert phase_id is None


class TestAddPhaseToRoadmap:
    """Tests for add_phase_to_roadmap function."""

    def test_adds_new_phase_to_empty_roadmap(self, tmp_path):
        """Add phase to an empty ROADMAP.yaml."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        roadmap_file.write_text("# Empty roadmap\n")

        success = add_phase_to_roadmap(
            phase_id="PHASE-001",
            phase_name="PHASE-001: Test Phase",
            source_file="ADRs/ADR-001.md",
            dependencies=[],
            roadmap_path=str(roadmap_file),
        )

        assert success is True

        # Verify the file was updated
        import yaml
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert "phases" in data
        assert len(data["phases"]) == 1
        assert data["phases"][0]["id"] == "PHASE-001"
        assert data["phases"][0]["status"] == "pending"
        assert data["phases"][0]["source"] == "ADRs/ADR-001.md"

    def test_adds_phase_with_dependencies(self, tmp_path):
        """Add phase with dependencies to ROADMAP."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        roadmap_file.write_text("phases: []\n")

        success = add_phase_to_roadmap(
            phase_id="PHASE-002",
            phase_name="PHASE-002: Dependent Phase",
            source_file="ADRs/ADR-002.md",
            dependencies=["PHASE-001"],
            roadmap_path=str(roadmap_file),
        )

        assert success is True

        import yaml
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert data["phases"][0]["dependencies"] == ["PHASE-001"]

    def test_prevents_duplicate_phase(self, tmp_path):
        """Prevent adding duplicate phase ID."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        import yaml
        initial_data = {
            "phases": [{"id": "PHASE-001", "title": "Existing", "status": "active"}]
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_data, f)

        # Try to add same phase again
        success = add_phase_to_roadmap(
            phase_id="PHASE-001",
            phase_name="PHASE-001: Duplicate",
            source_file="ADRs/ADR-001.md",
            dependencies=[],
            roadmap_path=str(roadmap_file),
        )

        assert success is False  # Should fail due to duplicate

        # Verify original wasn't modified
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert len(data["phases"]) == 1
        assert data["phases"][0]["title"] == "Existing"

    def test_adds_changelog_entry(self, tmp_path):
        """Verify changelog entry is created."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        roadmap_file.write_text("phases: []\nchangelog: []\n")

        add_phase_to_roadmap(
            phase_id="PHASE-003",
            phase_name="PHASE-003: New Phase",
            source_file="ADRs/ADR-003.md",
            dependencies=[],
            roadmap_path=str(roadmap_file),
        )

        import yaml
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert len(data["changelog"]) == 1
        assert "phase_added" in data["changelog"][0]["action"]
        assert "PHASE-003" in data["changelog"][0]["details"]


class TestUpdateRoadmapStatus:
    """Tests for MemoryAgent.update_roadmap_status()."""

    def test_updates_phase_to_complete(self, tmp_path):
        """Update phase status from pending to complete."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        context_file = tmp_path / "context.yaml"
        context_file.write_text("focus: test\n")

        import yaml
        initial_data = {
            "meta": {"last_updated": "2026-01-01"},
            "phases": [
                {"id": "PHASE-001", "title": "Test Phase", "status": "active", "dependencies": []}
            ],
            "active_phases": ["PHASE-001"],
            "changelog": []
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_data, f)

        # Update status
        agent = MemoryAgent(dispatcher=None)
        success = agent.update_roadmap_status(
            phase_id="PHASE-001",
            new_status="complete",
            roadmap_path=str(roadmap_file),
        )

        assert success is True

        # Verify the update
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert data["phases"][0]["status"] == "complete"
        assert "PHASE-001" not in data["active_phases"]
        assert len(data["changelog"]) == 1
        assert "complete" in data["changelog"][0]["details"]

    def test_activates_dependent_phase_on_completion(self, tmp_path):
        """When phase completes, dependent phases become active."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        context_file = tmp_path / "context.yaml"
        context_file.write_text("focus: test\n")

        import yaml
        initial_data = {
            "meta": {},
            "phases": [
                {"id": "PHASE-001", "title": "First", "status": "active", "dependencies": []},
                {"id": "PHASE-002", "title": "Second", "status": "pending", "dependencies": ["PHASE-001"]},
            ],
            "active_phases": ["PHASE-001"],
            "changelog": []
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_data, f)

        # Complete PHASE-001
        agent = MemoryAgent(dispatcher=None)
        success = agent.update_roadmap_status(
            phase_id="PHASE-001",
            new_status="complete",
            roadmap_path=str(roadmap_file),
        )

        assert success is True

        # Verify PHASE-002 became active
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)

        assert data["phases"][0]["status"] == "complete"
        assert data["phases"][1]["status"] == "active"
        assert "PHASE-002" in data["active_phases"]
        assert "PHASE-001" not in data["active_phases"]

    def test_returns_false_for_nonexistent_phase(self, tmp_path):
        """Return False when phase doesn't exist."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        context_file = tmp_path / "context.yaml"
        context_file.write_text("focus: test\n")

        import yaml
        initial_data = {"phases": [], "changelog": []}
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_data, f)

        agent = MemoryAgent(dispatcher=None)
        success = agent.update_roadmap_status(
            phase_id="PHASE-NONEXISTENT",
            new_status="complete",
            roadmap_path=str(roadmap_file),
        )

        assert success is False


class TestGetNextActivePhases:
    """Tests for get_next_active_phases dependency resolution."""

    def test_no_phases_activated_when_dependencies_not_met(self):
        """Phases with incomplete dependencies stay inactive."""
        phases = [
            {"id": "PHASE-001", "status": "active", "dependencies": []},
            {"id": "PHASE-002", "status": "pending", "dependencies": ["PHASE-001", "PHASE-003"]},
            {"id": "PHASE-003", "status": "pending", "dependencies": []},
        ]

        # PHASE-001 completes, but PHASE-002 still needs PHASE-003
        newly_active = get_next_active_phases(phases, "PHASE-001")
        assert "PHASE-002" not in newly_active

    def test_phase_activated_when_all_dependencies_complete(self):
        """Phase becomes active when all dependencies complete."""
        phases = [
            {"id": "PHASE-001", "status": "complete", "dependencies": []},
            {"id": "PHASE-002", "status": "pending", "dependencies": ["PHASE-001"]},
        ]

        newly_active = get_next_active_phases(phases, "PHASE-001")
        assert "PHASE-002" in newly_active

    def test_multiple_phases_activated(self):
        """Multiple phases can be activated at once."""
        phases = [
            {"id": "PHASE-001", "status": "complete", "dependencies": []},
            {"id": "PHASE-002", "status": "pending", "dependencies": ["PHASE-001"]},
            {"id": "PHASE-003", "status": "pending", "dependencies": ["PHASE-001"]},
        ]

        newly_active = get_next_active_phases(phases, "PHASE-001")
        assert "PHASE-002" in newly_active
        assert "PHASE-003" in newly_active


class TestUpdateRoadmapOnPhaseComplete:
    """Tests for _update_roadmap_on_phase_complete helper function."""

    def test_updates_roadmap_successfully(self, tmp_path):
        """Successfully update ROADMAP when phase completes."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        context_file = tmp_path / "context.yaml"

        # Create context.yaml (required by MemoryAgent)
        context_file.write_text("focus: test\n")

        import yaml
        initial_data = {
            "meta": {},
            "phases": [
                {"id": "PHASE-TEST", "title": "Test", "status": "active", "dependencies": []}
            ],
            "active_phases": ["PHASE-TEST"],
            "changelog": []
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_data, f)

        # Need to create context.yaml in expected location for MemoryAgent
        default_context = tmp_path / ".claude" / "context.yaml"
        default_context.parent.mkdir(parents=True, exist_ok=True)
        default_context.write_text("focus: test\n")

        # Change to tmp_path so MemoryAgent finds context.yaml
        import os
        old_cwd = os.getcwd()
        try:
            os.chdir(tmp_path)

            success = _update_roadmap_on_phase_complete(
                phase_id="PHASE-TEST",
                roadmap_path=str(roadmap_file),
            )

            assert success is True

            # Verify update
            with open(roadmap_file) as f:
                data = yaml.safe_load(f)

            assert data["phases"][0]["status"] == "complete"
            assert "PHASE-TEST" not in data["active_phases"]
        finally:
            os.chdir(old_cwd)


class TestEndToEndPhaseCompletion:
    """End-to-end tests for the full phase completion flow."""

    def test_full_flow_phase_creation_and_completion(self, tmp_path):
        """Test complete flow: create phase -> complete -> verify ROADMAP."""
        # Setup directory structure
        ssot_dir = tmp_path / ".claude" / "PM" / "SSoT"
        ssot_dir.mkdir(parents=True)
        adrs_dir = ssot_dir / "ADRs"
        adrs_dir.mkdir()

        roadmap_file = ssot_dir / "ROADMAP.yaml"
        context_file = tmp_path / ".claude" / "context.yaml"

        # Create minimal ADR
        adr_file = adrs_dir / "ADR-TEST.md"
        adr_file.write_text("""# ADR-TEST: Test Decision

## Context
Testing ROADMAP sync.

## Decision
Implement test.

## Consequences
Test passes.
""")

        # Create context.yaml
        context_file.write_text("focus: testing\n")

        # Create initial empty ROADMAP
        import yaml
        initial_roadmap = {
            "meta": {"last_updated": "2026-01-24"},
            "phases": [],
            "active_phases": [],
            "changelog": []
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(initial_roadmap, f)

        # Step 1: Add phase to ROADMAP (simulating dispatcher)
        success = add_phase_to_roadmap(
            phase_id="PHASE-TEST",
            phase_name="PHASE-TEST: Integration Test",
            source_file="ADRs/ADR-TEST.md",
            dependencies=[],
            roadmap_path=str(roadmap_file),
        )
        assert success is True

        # Verify phase was added
        with open(roadmap_file) as f:
            data = yaml.safe_load(f)
        assert len(data["phases"]) == 1
        assert data["phases"][0]["id"] == "PHASE-TEST"
        assert data["phases"][0]["status"] == "pending"

        # Step 2: Complete the phase (simulating execution completion)
        import os
        old_cwd = os.getcwd()
        try:
            os.chdir(tmp_path)

            agent = MemoryAgent(dispatcher=None)
            success = agent.update_roadmap_status(
                phase_id="PHASE-TEST",
                new_status="complete",
                roadmap_path=str(roadmap_file),
            )
            assert success is True

            # Step 3: Verify final state
            with open(roadmap_file) as f:
                final_data = yaml.safe_load(f)

            assert final_data["phases"][0]["status"] == "complete"
            assert "PHASE-TEST" not in final_data["active_phases"]
            assert len(final_data["changelog"]) >= 2  # Added + completed

        finally:
            os.chdir(old_cwd)

    def test_dependency_chain_activation(self, tmp_path):
        """Test that completing a phase activates dependent phases."""
        roadmap_file = tmp_path / "ROADMAP.yaml"
        context_file = tmp_path / ".claude" / "context.yaml"
        context_file.parent.mkdir(parents=True, exist_ok=True)
        context_file.write_text("focus: test\n")

        import yaml

        # Create ROADMAP with dependency chain:
        # PHASE-001 (active) -> PHASE-002 (pending) -> PHASE-003 (pending)
        roadmap_data = {
            "meta": {},
            "phases": [
                {"id": "PHASE-001", "title": "First", "status": "active", "dependencies": []},
                {"id": "PHASE-002", "title": "Second", "status": "pending", "dependencies": ["PHASE-001"]},
                {"id": "PHASE-003", "title": "Third", "status": "pending", "dependencies": ["PHASE-002"]},
            ],
            "active_phases": ["PHASE-001"],
            "changelog": []
        }
        with open(roadmap_file, "w") as f:
            yaml.dump(roadmap_data, f)

        import os
        old_cwd = os.getcwd()
        try:
            os.chdir(tmp_path)

            agent = MemoryAgent(dispatcher=None)

            # Complete PHASE-001
            success = agent.update_roadmap_status(
                phase_id="PHASE-001",
                new_status="complete",
                roadmap_path=str(roadmap_file),
            )
            assert success is True

            with open(roadmap_file) as f:
                data = yaml.safe_load(f)

            # PHASE-002 should now be active
            assert data["phases"][0]["status"] == "complete"
            assert data["phases"][1]["status"] == "active"
            assert data["phases"][2]["status"] == "pending"  # Still waiting on PHASE-002
            assert "PHASE-002" in data["active_phases"]
            assert "PHASE-001" not in data["active_phases"]

            # Complete PHASE-002
            success = agent.update_roadmap_status(
                phase_id="PHASE-002",
                new_status="complete",
                roadmap_path=str(roadmap_file),
            )
            assert success is True

            with open(roadmap_file) as f:
                data = yaml.safe_load(f)

            # PHASE-003 should now be active
            assert data["phases"][1]["status"] == "complete"
            assert data["phases"][2]["status"] == "active"
            assert "PHASE-003" in data["active_phases"]
            assert "PHASE-002" not in data["active_phases"]

        finally:
            os.chdir(old_cwd)
