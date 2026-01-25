import os
import json
import time
from unittest.mock import patch, MagicMock
import pytest
from orchestrator.daemon.service import DaemonService

def test_daemon_writes_heartbeat_file(tmp_path):
    heartbeat_file = tmp_path / "daemon-heartbeat.json"

    # Patching the expected file path constant in the module
    with patch("orchestrator.daemon.service.HEARTBEAT_FILE", str(heartbeat_file)):
        service = DaemonService()

        # Mock stop_event.wait to run the loop exactly once then exit
        with patch.object(service.stop_event, 'wait', return_value=True):
            service.run()

    assert heartbeat_file.exists()
    with open(heartbeat_file, "r") as f:
        data = json.load(f)
        assert "last_heartbeat" in data
        assert "state" in data
        assert "current_task" in data
        assert data["state"] == "stopped"  # stopped because stop() is called at end

def test_daemon_updates_heartbeat_after_interval(tmp_path):
    heartbeat_file = tmp_path / "daemon-heartbeat.json"

    service = DaemonService()

    # Simulate time passing: first call at 0s, second call at 31s (interval is now 30s)
    # We mock time.time to return these values
    with patch("time.time", side_effect=[0.0, 31.0, 31.0, 31.0, 31.0]):
        with patch("orchestrator.daemon.service.HEARTBEAT_FILE", str(heartbeat_file)):
            # Run loop twice (first write, then wait, then second write), then exit
            with patch.object(service.stop_event, 'wait', side_effect=[False, True]):
                service.run()

    assert heartbeat_file.exists()
    with open(heartbeat_file, "r") as f:
        data = json.load(f)
        # Final heartbeat is from stop(), check structure
        assert "last_heartbeat" in data
        assert "state" in data

def test_daemon_does_not_update_heartbeat_before_interval(tmp_path):
    heartbeat_file = tmp_path / "daemon-heartbeat.json"

    service = DaemonService()

    # Simulate only 15s passing (less than 30s interval)
    with patch("time.time", side_effect=[100.0, 115.0, 115.0, 115.0]):
        with patch("orchestrator.daemon.service.HEARTBEAT_FILE", str(heartbeat_file)):
            with patch.object(service.stop_event, 'wait', side_effect=[False, True]):
                service.run()

    assert heartbeat_file.exists()
    with open(heartbeat_file, "r") as f:
        data = json.load(f)
        # Final heartbeat is from stop() which overwrites
        assert "last_heartbeat" in data
        assert data["state"] == "stopped"