"""Tests for the Applicator module."""

import pytest
import os
import json
from datetime import datetime, timedelta
from pathlib import Path
from orchestrator.learning.applicator import (
    Applicator,
    ApplyResult,
    ValidationResult,
    ProbationaryChange,
)


@pytest.fixture
def temp_paths(tmp_path):
    """Fixture for temporary config and history paths."""
    config_path = tmp_path / "learning.yaml"
    history_path = tmp_path / "history.json"
    return config_path, history_path


@pytest.fixture
def layer2_paths(tmp_path):
    """Fixture for Layer 2 tests with all required paths."""
    config_path = tmp_path / "learning.yaml"
    history_path = tmp_path / "history.json"
    probationary_path = tmp_path / "probationary.json"
    inbox_path = tmp_path / "INBOX.md"
    return config_path, history_path, probationary_path, inbox_path

def test_validate_change_valid():
    """Test validation with a valid recommendation."""
    applicator = Applicator()
    recommendation = {"type": "threshold", "key": "timeout", "value": 30}
    result = applicator.validate_change(recommendation)
    assert result.is_valid is True
    assert len(result.errors) == 0

def test_validate_change_invalid_type():
    """Test validation with an invalid recommendation type."""
    applicator = Applicator()
    recommendation = {"type": "invalid", "key": "timeout", "value": 30}
    result = applicator.validate_change(recommendation)
    assert result.is_valid is False
    assert any("Invalid type" in err for err in result.errors)

def test_validate_change_missing_fields():
    """Test validation with missing required fields."""
    applicator = Applicator()
    recommendation = {"type": "threshold"}
    result = applicator.validate_change(recommendation)
    assert result.is_valid is False
    err_str = "".join(result.errors)
    assert "must have a 'key'" in err_str
    assert "must have a 'value'" in err_str

def test_apply_immediate(temp_paths):
    """Test immediate application of a recommendation."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    recommendation = {"type": "threshold", "key": "timeout", "value": 45}
    
    result = applicator.apply_recommendation(recommendation, "immediate")
    
    assert result.status == "applied"
    assert result.strategy == "immediate"
    assert result.recommendation == recommendation
    
    # Check config
    applicator.learning_config.load()
    assert applicator.learning_config.get_threshold("timeout") == 45
    
    # Check history
    history = applicator.get_application_history()
    assert len(history) == 1
    assert history[0]["application_id"] == result.application_id
    assert history[0]["status"] == "applied"

def test_apply_staged(temp_paths):
    """Test staged application (recorded but not applied to config)."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    recommendation = {"type": "pattern", "key": "error_rate", "value": 0.05}
    
    result = applicator.apply_recommendation(recommendation, "staged")
    
    assert result.status == "staged"
    
    # Check config (should NOT be updated)
    applicator.learning_config.load()
    assert applicator.learning_config.get_pattern("error_rate") is None
    
    # Check history
    history = applicator.get_application_history()
    assert len(history) == 1
    assert history[0]["status"] == "staged"

def test_apply_experimental(temp_paths):
    """Test experimental application."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    recommendation = {"type": "rule", "key": "retry_logic", "value": "aggressive"}
    
    result = applicator.apply_recommendation(recommendation, "experimental")
    
    assert result.status == "experimental"
    
    # Check config (should NOT be updated for experimental by default in this impl)
    applicator.learning_config.load()
    assert applicator.learning_config.get_rule("retry_logic") is None
    
    # Check history
    history = applicator.get_application_history()
    assert history[0]["status"] == "experimental"

def test_rollback_applied(temp_paths):
    """Test rollback of an applied recommendation."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    
    # Set initial value
    applicator.learning_config.set_threshold("timeout", 30)
    applicator.learning_config.save()
    
    recommendation = {"type": "threshold", "key": "timeout", "value": 45}
    apply_result = applicator.apply_recommendation(recommendation, "immediate")
    
    # Re-verify applied
    applicator.learning_config.load()
    assert applicator.learning_config.get_threshold("timeout") == 45
    
    rollback_success = applicator.rollback(apply_result.application_id)
    assert rollback_success is True
    
    # Check config reverted
    applicator.learning_config.load()
    assert applicator.learning_config.get_threshold("timeout") == 30
    
    # Check history updated
    history = applicator.get_application_history()
    assert history[0]["status"] == "rolled_back"

def test_rollback_staged(temp_paths):
    """Test rollback of a staged recommendation (just status change)."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    
    recommendation = {"type": "threshold", "key": "timeout", "value": 45}
    apply_result = applicator.apply_recommendation(recommendation, "staged")
    
    rollback_success = applicator.rollback(apply_result.application_id)
    assert rollback_success is True
    
    # Check history updated
    history = applicator.get_application_history()
    assert history[0]["status"] == "rolled_back"

def test_get_history_persistence(temp_paths):
    """Test that history is persisted and reloaded correctly."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    recommendation = {"type": "rule", "key": "always_test", "value": True}
    
    applicator.apply_recommendation(recommendation, "immediate")
    
    # Create new applicator with same path
    new_applicator = Applicator(str(config_path), str(history_path))
    assert len(new_applicator.get_application_history()) == 1
    assert new_applicator.get_application_history()[0]["recommendation"]["key"] == "always_test"

def test_rollback_non_existent():
    """Test rollback with invalid application ID."""
    applicator = Applicator()
    assert applicator.rollback("non-existent-id") is False

def test_apply_unknown_strategy(temp_paths):
    """Test application with an unknown strategy."""
    config_path, history_path = temp_paths
    applicator = Applicator(str(config_path), str(history_path))
    recommendation = {"type": "threshold", "key": "timeout", "value": 45}

    result = applicator.apply_recommendation(recommendation, "unknown")
    assert result.status == "failed"
    assert "Unknown strategy" in result.details


# ==============================================================================
# Layer 2: Probationary Change Tests
# ==============================================================================


class TestProbationaryChange:
    """Tests for the ProbationaryChange dataclass."""

    def test_to_dict(self):
        """Test serialization to dictionary."""
        change = ProbationaryChange(
            change_id="test-123",
            recommendation={"type": "threshold", "key": "timeout", "value": 60},
            old_value=30,
            applied_at="2026-01-17T10:00:00",
            expires_at="2026-01-17T12:00:00",
        )
        data = change.to_dict()
        assert data["change_id"] == "test-123"
        assert data["recommendation"]["key"] == "timeout"
        assert data["old_value"] == 30
        assert data["status"] == "probationary"
        assert data["rollback_threshold"] == 0.8

    def test_from_dict(self):
        """Test deserialization from dictionary."""
        data = {
            "change_id": "test-456",
            "recommendation": {"type": "rule", "key": "model", "value": "pro"},
            "old_value": "flash",
            "applied_at": "2026-01-17T10:00:00",
            "expires_at": "2026-01-17T12:00:00",
            "status": "probationary",
            "rollback_threshold": 0.8,
            "vetoed_by_hd": False,
            "success_rate": 0.95,
            "tasks_since_applied": 5,
        }
        change = ProbationaryChange.from_dict(data)
        assert change.change_id == "test-456"
        assert change.recommendation["key"] == "model"
        assert change.old_value == "flash"
        assert change.success_rate == 0.95
        assert change.tasks_since_applied == 5


class TestApplyLayer2:
    """Tests for Layer 2 (probationary) application."""

    def test_apply_probationary_applies_config(self, layer2_paths):
        """Test that probationary strategy applies changes to config."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        # Set initial value
        applicator.learning_config.set_threshold("timeout", 30)
        applicator.learning_config.save()

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        assert result.status == "probationary"
        assert result.strategy == "probationary"
        assert "Veto window ends" in result.details

        # Verify config was updated
        applicator.learning_config.load()
        assert applicator.learning_config.get_threshold("timeout") == 60

    def test_apply_probationary_creates_tracking_record(self, layer2_paths):
        """Test that probationary changes are tracked."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Check probationary tracking
        active = applicator.get_active_probationary_changes()
        assert len(active) == 1
        assert active[0].change_id == result.application_id
        assert active[0].recommendation["key"] == "timeout"
        assert active[0].old_value is None
        assert active[0].status == "probationary"

    def test_apply_probationary_sets_expiry(self, layer2_paths):
        """Test that probationary changes have correct expiry time."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        change = applicator.get_probationary_change(result.application_id)
        expires_at = datetime.fromisoformat(change.expires_at)
        applied_at = datetime.fromisoformat(change.applied_at)

        # Should be approximately 2 hours
        diff = expires_at - applied_at
        assert timedelta(hours=1, minutes=59) < diff < timedelta(hours=2, minutes=1)

    def test_probationary_persistence(self, layer2_paths):
        """Test that probationary changes persist across instances."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths

        # First applicator
        applicator1 = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )
        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator1.apply_recommendation(recommendation, "probationary")

        # New applicator instance
        applicator2 = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )
        active = applicator2.get_active_probationary_changes()
        assert len(active) == 1
        assert active[0].change_id == result.application_id


class TestVetoChange:
    """Tests for HD veto functionality."""

    def test_veto_within_window_succeeds(self, layer2_paths):
        """Test that veto within the window succeeds."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        # Set initial value
        applicator.learning_config.set_threshold("timeout", 30)
        applicator.learning_config.save()

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Veto the change
        veto_success = applicator.veto_change(result.application_id, reason="Not needed")
        assert veto_success is True

        # Verify config was reverted
        applicator.learning_config.load()
        assert applicator.learning_config.get_threshold("timeout") == 30

        # Verify status updated
        change = applicator.get_probationary_change(result.application_id)
        assert change.status == "vetoed"
        assert change.vetoed_by_hd is True
        assert change.veto_reason == "Not needed"

    def test_veto_after_window_fails(self, layer2_paths):
        """Test that veto after window expiry fails."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Manually set expires_at to the past
        change = applicator.get_probationary_change(result.application_id)
        change.expires_at = (datetime.now() - timedelta(hours=1)).isoformat()
        applicator._save_probationary()

        # Veto should fail
        veto_success = applicator.veto_change(result.application_id)
        assert veto_success is False

    def test_veto_non_existent_fails(self, layer2_paths):
        """Test that vetoing non-existent change fails."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        veto_success = applicator.veto_change("non-existent-id")
        assert veto_success is False


class TestApproveChange:
    """Tests for early approval functionality."""

    def test_approve_promotes_to_stable(self, layer2_paths):
        """Test that approve promotes change to stable."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        approve_success = applicator.approve_change(result.application_id)
        assert approve_success is True

        # Verify status updated
        change = applicator.get_probationary_change(result.application_id)
        assert change.status == "stable"

        # Verify history updated
        history = applicator.get_application_history()
        assert history[0]["status"] == "stable"

    def test_approve_non_probationary_fails(self, layer2_paths):
        """Test that approving non-probationary change fails."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # First approve
        applicator.approve_change(result.application_id)

        # Second approve should fail (already stable)
        approve_success = applicator.approve_change(result.application_id)
        assert approve_success is False


class TestCheckProbationaryStatus:
    """Tests for periodic probationary status checks."""

    def test_expired_change_promoted_to_stable(self, layer2_paths):
        """Test that expired changes are promoted to stable."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Manually set expires_at to the past
        change = applicator.get_probationary_change(result.application_id)
        change.expires_at = (datetime.now() - timedelta(hours=1)).isoformat()
        applicator._save_probationary()

        # Check status
        actions = applicator.check_probationary_status()

        assert len(actions) == 1
        assert actions[0]["action"] == "promote"
        assert actions[0]["change_id"] == result.application_id
        assert actions[0]["new_status"] == "stable"

    def test_degraded_performance_triggers_rollback(self, layer2_paths):
        """Test that performance degradation triggers rollback."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        # Set initial value
        applicator.learning_config.set_threshold("timeout", 30)
        applicator.learning_config.save()

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Simulate performance degradation
        applicator.update_probationary_metrics(
            result.application_id,
            success_rate=0.5,  # Below 0.8 threshold
            tasks_count=10,
        )

        # Check status
        actions = applicator.check_probationary_status()

        assert len(actions) == 1
        assert actions[0]["action"] == "rollback"
        assert actions[0]["reason"] == "performance_degraded"

        # Verify config reverted
        applicator.learning_config.load()
        assert applicator.learning_config.get_threshold("timeout") == 30

    def test_vetoed_change_triggers_rollback(self, layer2_paths):
        """Test that vetoed flag triggers rollback during check."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        # Set initial value
        applicator.learning_config.set_threshold("timeout", 30)
        applicator.learning_config.save()

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Manually set vetoed flag (simulating external veto)
        change = applicator.get_probationary_change(result.application_id)
        change.vetoed_by_hd = True
        change.veto_reason = "External veto"
        applicator._save_probationary()

        # Check status
        actions = applicator.check_probationary_status()

        assert len(actions) == 1
        assert actions[0]["action"] == "rollback"
        assert actions[0]["reason"] == "hd_veto"


class TestUpdateProbationaryMetrics:
    """Tests for updating probationary change metrics."""

    def test_update_metrics(self, layer2_paths):
        """Test that metrics are updated correctly."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        applicator.update_probationary_metrics(
            result.application_id,
            success_rate=0.92,
            tasks_count=15,
        )

        change = applicator.get_probationary_change(result.application_id)
        assert change.success_rate == 0.92
        assert change.tasks_since_applied == 15

    def test_update_metrics_non_probationary_ignored(self, layer2_paths):
        """Test that updating non-probationary change is ignored."""
        config_path, history_path, probationary_path, inbox_path = layer2_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {"type": "threshold", "key": "timeout", "value": 60}
        result = applicator.apply_recommendation(recommendation, "probationary")

        # Approve to make it stable
        applicator.approve_change(result.application_id)

        # Try to update metrics (should be ignored)
        applicator.update_probationary_metrics(
            result.application_id,
            success_rate=0.5,
            tasks_count=20,
        )

        # Metrics should remain unchanged
        change = applicator.get_probationary_change(result.application_id)
        assert change.success_rate == 1.0  # Default value
        assert change.tasks_since_applied == 0


# ==============================================================================
# Layer 3: ADR Draft Generation Tests
# ==============================================================================


@pytest.fixture
def layer3_paths(tmp_path):
    """Fixture for Layer 3 tests with all required paths."""
    config_path = tmp_path / "learning.yaml"
    history_path = tmp_path / "history.json"
    probationary_path = tmp_path / "probationary.json"
    inbox_path = tmp_path / "PM" / "INBOX.md"
    adr_base_path = tmp_path / "PM" / "SSoT" / "ADRs"
    journal_path = tmp_path / "learning_journal.yaml"
    return (
        config_path,
        history_path,
        probationary_path,
        inbox_path,
        adr_base_path,
        journal_path,
    )


class TestDraftLayer3:
    """Tests for Layer 3 ADR draft generation."""

    def test_draft_layer_3_creates_adr_file(self, layer3_paths):
        """Test that draft_layer_3 creates an ADR draft file."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-001",
            "target": "tdd_timeout",
            "rationale": "TDD cycles frequently timeout on large test suites",
            "category": "workflow",
            "action": "increase",
            "suggested_steps": ["Increase timeout from 300s to 600s"],
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        assert result.status == "draft"
        assert result.strategy == "layer_3"
        assert result.adr_path is not None
        assert "DRAFT-REC-001.md" in result.adr_path

        # Verify file exists
        adr_file = Path(result.adr_path)
        assert adr_file.exists()

    def test_draft_layer_3_adr_content_format(self, layer3_paths):
        """Test that the generated ADR has correct format."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-002",
            "target": "qa_model_routing",
            "rationale": "QA stage shows better accuracy with Opus model",
            "pattern_id": "PAT-QA-001",
            "category": "prompt",
            "action": "update_routing",
            "suggested_steps": [
                "Update QA routing to prefer Opus",
                "Monitor cost increase",
            ],
            "context": "Last 10 QA runs showed 20% improvement with Opus",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        # Read and verify content
        adr_content = Path(result.adr_path).read_text()

        # Check required sections
        assert "**Status:** DRAFT" in adr_content
        assert "## Context" in adr_content
        assert "## Decision" in adr_content
        assert "## Consequences" in adr_content
        assert "## Approval Workflow" in adr_content

        # Check recommendation data is included
        assert "qa_model_routing" in adr_content or "Qa Model Routing" in adr_content
        assert "PAT-QA-001" in adr_content
        assert "QA stage shows better accuracy" in adr_content
        assert "Update QA routing to prefer Opus" in adr_content
        assert "20% improvement with Opus" in adr_content

    def test_draft_layer_3_missing_rationale_fails(self, layer3_paths):
        """Test that missing rationale causes failure."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-003",
            "target": "some_target",
            # Missing rationale
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        assert result.status == "failed"
        assert "rationale" in result.details.lower()

    def test_draft_layer_3_generates_id_if_missing(self, layer3_paths):
        """Test that a recommendation ID is generated if not provided."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            # No id provided
            "target": "auto_id_target",
            "rationale": "Testing auto ID generation",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        assert result.status == "draft"
        assert result.adr_path is not None
        assert "DRAFT-REC-" in result.adr_path

    def test_draft_layer_3_records_in_history(self, layer3_paths):
        """Test that draft is recorded in application history."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-004",
            "target": "history_test",
            "rationale": "Testing history recording",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        history = applicator.get_application_history()
        assert len(history) == 1
        assert history[0]["status"] == "draft"
        assert history[0]["strategy"] == "layer_3"
        assert history[0]["adr_path"] == result.adr_path

    def test_draft_layer_3_writes_to_journal(self, layer3_paths):
        """Test that draft creation is logged to learning journal."""
        import yaml

        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-005",
            "target": "journal_test",
            "rationale": "Testing journal logging",
            "category": "workflow",
            "pattern_id": "PAT-JRN-001",
        }

        applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        # Verify journal was created and contains entry
        assert journal_path.exists()
        with open(journal_path) as f:
            journal_data = yaml.safe_load(f)

        assert "drafts" in journal_data
        assert len(journal_data["drafts"]) == 1

        draft_entry = journal_data["drafts"][0]
        assert draft_entry["id"] == "REC-005"
        assert draft_entry["layer"] == 3
        assert draft_entry["status"] == "draft"
        assert draft_entry["target"] == "journal_test"
        assert draft_entry["category"] == "workflow"
        assert draft_entry["pattern_id"] == "PAT-JRN-001"

    def test_draft_layer_3_notifies_inbox(self, layer3_paths):
        """Test that INBOX notification is written."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths

        # Create INBOX.md first
        inbox_path.parent.mkdir(parents=True, exist_ok=True)
        inbox_path.write_text("# INBOX\n\n---\n\n")

        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-006",
            "target": "inbox_test",
            "rationale": "Testing INBOX notification",
        }

        applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        # Verify INBOX contains notification
        inbox_content = inbox_path.read_text()
        assert "Layer 3 ADR Draft" in inbox_content
        assert "REC-006" in inbox_content
        assert "inbox_test" in inbox_content

    def test_draft_layer_3_default_values(self, layer3_paths):
        """Test that default values are used for optional fields."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        # Minimal recommendation with only required fields
        recommendation = {
            "id": "REC-007",
            "rationale": "Minimal recommendation",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        adr_content = Path(result.adr_path).read_text()

        # Check defaults are used
        assert "Unknown Target" in adr_content
        assert "investigation" in adr_content
        assert "investigate" in adr_content
        assert "N/A" in adr_content  # pattern_id default

    def test_draft_layer_3_title_from_target(self, layer3_paths):
        """Test that target is converted to readable title."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-008",
            "target": "some_snake_case_target",
            "rationale": "Testing title generation",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        adr_content = Path(result.adr_path).read_text()
        assert "Some Snake Case Target" in adr_content

    def test_draft_layer_3_with_error_signature(self, layer3_paths):
        """Test that error signature is included in ADR context."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-009",
            "target": "error_handling",
            "rationale": "Recurring timeout errors detected",
            "error_signature": "TimeoutError: TDD cycle exceeded 300s",
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        adr_content = Path(result.adr_path).read_text()
        assert "Error Signature:" in adr_content
        assert "TimeoutError: TDD cycle exceeded 300s" in adr_content

    def test_draft_layer_3_multiple_suggested_steps(self, layer3_paths):
        """Test that multiple suggested steps are formatted correctly."""
        config_path, history_path, probationary_path, inbox_path, adr_base_path, journal_path = layer3_paths
        applicator = Applicator(
            str(config_path),
            str(history_path),
            str(probationary_path),
            str(inbox_path),
        )

        recommendation = {
            "id": "REC-010",
            "target": "multi_step_action",
            "rationale": "Complex change requiring multiple steps",
            "suggested_steps": [
                "Step 1: Analyze current state",
                "Step 2: Implement change",
                "Step 3: Verify results",
            ],
        }

        result = applicator.draft_layer_3(
            recommendation,
            adr_base_path=str(adr_base_path),
            journal_path=str(journal_path),
        )

        adr_content = Path(result.adr_path).read_text()
        assert "- Step 1: Analyze current state" in adr_content
        assert "- Step 2: Implement change" in adr_content
        assert "- Step 3: Verify results" in adr_content
