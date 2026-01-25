import json
import pytest
from pathlib import Path
from orchestrator.daemon.state import StateManager

def test_get_execution_state_returns_none_initially(tmp_path):
    state_file = tmp_path / "daemon-state.json"
    manager = StateManager(str(state_file))
    assert manager.get_execution_state() is None

def test_set_execution_state_updates_memory(tmp_path):
    state_file = tmp_path / "daemon-state.json"
    manager = StateManager(str(state_file))
    
    manager.set_execution_state(task="initialize_project", stage="planning")
    
    state = manager.get_execution_state()
    assert state == {"task": "initialize_project", "stage": "planning"}

def test_save_and_load_persists_execution_state(tmp_path):
    state_file = tmp_path / "daemon-state.json"
    manager = StateManager(str(state_file))
    
    task_name = "fix_bug"
    stage_name = "red"
    manager.set_execution_state(task=task_name, stage=stage_name)
    manager.save()
    
    # Verify file content
    with open(state_file, "r") as f:
        data = json.load(f)
        assert data["execution_state"] == {"task": task_name, "stage": stage_name}
    
    # Verify loading into new instance
    new_manager = StateManager(str(state_file))
    new_manager.load()
    assert new_manager.get_execution_state() == {"task": task_name, "stage": stage_name}

def test_clear_removes_execution_state(tmp_path):
    state_file = tmp_path / "daemon-state.json"
    manager = StateManager(str(state_file))
    
    manager.set_execution_state(task="task", stage="stage")
    manager.clear()
    
    assert manager.get_execution_state() is None

def test_load_handles_missing_execution_state_key(tmp_path):
    state_file = tmp_path / "daemon-state.json"
    # Create a file with only activations
    with open(state_file, "w") as f:
        json.dump({"activations": {}}, f)
        
    manager = StateManager(str(state_file))
    manager.load()
    
    assert manager.get_execution_state() is None