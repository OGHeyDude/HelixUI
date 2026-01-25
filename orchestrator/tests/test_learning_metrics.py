"""Tests for orchestrator/learning/metrics.py - MetricsCapture config snapshot isolation."""

import copy
import pytest

from orchestrator.learning.metrics import MetricsCapture


class TestMetricsCaptureIsolation:
    """Tests for config snapshot immutability and instance isolation."""

    @pytest.fixture
    def capture(self):
        """Create a fresh MetricsCapture instance."""
        return MetricsCapture()

    @pytest.fixture
    def sample_config(self):
        """Sample config with nested structures."""
        return {
            "timeout": 300,
            "max_retries": 3,
            "thresholds": {
                "retry_limit": 5,
                "timeout_factor": 1.5,
                "nested": {"deep_value": 100}
            }
        }

    def test_snapshot_is_deep_copy(self, capture, sample_config):
        """Modifying original config after snapshot should not affect snapshot."""
        snapshot = capture.capture_snapshot("TASK-001", sample_config)

        # Modify original config's nested dict
        sample_config["thresholds"]["retry_limit"] = 999
        sample_config["thresholds"]["nested"]["deep_value"] = 999

        # Snapshot should retain original values
        assert snapshot["config_snapshot"]["thresholds"]["retry_limit"] == 5
        assert snapshot["config_snapshot"]["thresholds"]["nested"]["deep_value"] == 100

    def test_snapshot_modification_does_not_affect_original(self, capture, sample_config):
        """Modifying snapshot should not affect original config."""
        original_timeout = sample_config["timeout"]
        original_threshold = sample_config["thresholds"]["retry_limit"]

        snapshot = capture.capture_snapshot("TASK-001", sample_config)

        # Modify the snapshot
        snapshot["config_snapshot"]["timeout"] = 999
        snapshot["config_snapshot"]["thresholds"]["retry_limit"] = 999

        # Original should be unchanged
        assert sample_config["timeout"] == original_timeout
        assert sample_config["thresholds"]["retry_limit"] == original_threshold

    def test_multiple_snapshots_are_independent(self, capture, sample_config):
        """Each snapshot should be completely independent."""
        snapshot1 = capture.capture_snapshot("TASK-001", sample_config)
        snapshot2 = capture.capture_snapshot("TASK-002", sample_config)

        # Modify snapshot1
        snapshot1["config_snapshot"]["thresholds"]["retry_limit"] = 111

        # snapshot2 should be unaffected
        assert snapshot2["config_snapshot"]["thresholds"]["retry_limit"] == 5

    def test_multiple_instances_do_not_share_state(self, sample_config):
        """Different MetricsCapture instances should not share any state."""
        capture1 = MetricsCapture()
        capture2 = MetricsCapture()

        snapshot1 = capture1.capture_snapshot("TASK-001", sample_config)

        # Modify sample_config
        sample_config["thresholds"]["timeout_factor"] = 99.9

        snapshot2 = capture2.capture_snapshot("TASK-002", sample_config)

        # Each instance captured its own snapshot at its point in time
        assert snapshot1["config_snapshot"]["thresholds"]["timeout_factor"] == 1.5
        assert snapshot2["config_snapshot"]["thresholds"]["timeout_factor"] == 99.9

    def test_snapshot_contains_required_fields(self, capture, sample_config):
        """Snapshot should contain task_id, timestamp, and config_snapshot."""
        snapshot = capture.capture_snapshot("TASK-001", sample_config)

        assert "task_id" in snapshot
        assert "timestamp" in snapshot
        assert "config_snapshot" in snapshot
        assert snapshot["task_id"] == "TASK-001"

    def test_missing_required_config_fields_raises(self, capture):
        """Missing required config fields should raise ValueError."""
        incomplete_config = {"timeout": 300}  # Missing max_retries and thresholds

        with pytest.raises(ValueError, match="Missing mandatory configuration fields"):
            capture.capture_snapshot("TASK-001", incomplete_config)

    def test_empty_config_raises(self, capture):
        """Empty config should raise ValueError."""
        with pytest.raises(ValueError, match="Missing mandatory configuration fields"):
            capture.capture_snapshot("TASK-001", {})

    def test_config_with_list_values_deep_copied(self, capture):
        """Config containing lists should also be deep copied."""
        config_with_lists = {
            "timeout": 300,
            "max_retries": 3,
            "thresholds": {
                "stages": ["tdd", "qa", "merge"],
                "values": [1, 2, 3]
            }
        }

        snapshot = capture.capture_snapshot("TASK-001", config_with_lists)

        # Modify original list
        config_with_lists["thresholds"]["stages"].append("cleanup")
        config_with_lists["thresholds"]["values"][0] = 999

        # Snapshot should retain original values
        assert snapshot["config_snapshot"]["thresholds"]["stages"] == ["tdd", "qa", "merge"]
        assert snapshot["config_snapshot"]["thresholds"]["values"] == [1, 2, 3]
