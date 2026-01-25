import json
import yaml
import pytest
from pathlib import Path
from orchestrator.cli import cli_main

def test_learn_command_missing_file(capsys):
    """Test hc learn when learning.yaml is missing."""
    exit_code = cli_main(["learn", "--path", "non_existent.yaml"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "No learnings found at non_existent.yaml" in captured.out

def test_learn_command_markdown_output(tmp_path, capsys):
    """Test hc learn with markdown output."""
    learning_path = tmp_path / "learning.yaml"
    metrics_path = tmp_path / "metrics.json"
    
    learning_data = {
        "thresholds": {"timeout": 30},
        "recommendations": [
            {"id": "REC-001", "target": "timeout", "action": "increase", "rationale": "Too many timeouts"}
        ]
    }
    with open(learning_path, "w") as f:
        yaml.dump(learning_data, f)
        
    metrics_data = {
        "completed_tasks": [
            {"task_id": "T1", "end_time": "2026-01-17T10:00:00Z", "final_status": "complete"},
            {"task_id": "T2", "end_time": "2026-01-17T11:00:00Z", "final_status": "blocked"}
        ]
    }
    with open(metrics_path, "w") as f:
        json.dump(metrics_data, f)
        
    exit_code = cli_main(["learn", "--path", str(learning_path), "--metrics", str(metrics_path)])
    captured = capsys.readouterr()
    
    assert exit_code == 0
    assert "Learnings Summary" in captured.out
    assert "Success Rate:   50.0%" in captured.out
    assert "Pending Recommendations:" in captured.out
    assert "[REC-001] increase timeout: Too many timeouts" in captured.out
    assert "Current Thresholds:" in captured.out
    assert "timeout: 30" in captured.out

def test_learn_command_json_output(tmp_path, capsys):
    """Test hc learn with json output."""
    learning_path = tmp_path / "learning.yaml"
    metrics_path = tmp_path / "metrics.json"
    
    learning_data = {"thresholds": {"retry": 5}}
    with open(learning_path, "w") as f:
        yaml.dump(learning_data, f)
    
    # Create empty metrics to avoid reading real metrics.json
    with open(metrics_path, "w") as f:
        json.dump({"completed_tasks": []}, f)
        
    exit_code = cli_main(["learn", "--path", str(learning_path), "--metrics", str(metrics_path), "--format", "json"])
    captured = capsys.readouterr()
    
    assert exit_code == 0
    data = json.loads(captured.out)
    assert data["thresholds"]["retry"] == 5
    assert data["summary"]["total_tasks"] == 0

def test_resume_command_dry_run(tmp_path, capsys):
    """Test hc resume --dry-run."""
    learning_path = tmp_path / "learning.yaml"
    learning_data = {
        "checkpoint": {
            "phase": "PHASE-015",
            "timestamp": "2026-01-17T12:00:00Z",
            "pending_recommendations": ["REC-001", "REC-002"]
        }
    }
    with open(learning_path, "w") as f:
        yaml.dump(learning_data, f)
        
    exit_code = cli_main(["resume", "--path", str(learning_path), "--dry-run"])
    captured = capsys.readouterr()
    
    assert exit_code == 0
    assert "Resuming Learning Cycle" in captured.out
    assert "Phase:      PHASE-015" in captured.out
    assert "Pending:    2 recommendations" in captured.out
    assert "Dry run: No state changes applied." in captured.out

def test_resume_command_execution(tmp_path, capsys):
    """Test hc resume execution."""
    learning_path = tmp_path / "learning.yaml"
    learning_data = {
        "checkpoint": {"phase": "PHASE-015"}
    }
    with open(learning_path, "w") as f:
        yaml.dump(learning_data, f)
        
    exit_code = cli_main(["resume", "--path", str(learning_path)])
    captured = capsys.readouterr()
    
    assert exit_code == 0
    assert "Resumed successfully from phase PHASE-015" in captured.out

def test_resume_no_checkpoint(tmp_path, capsys):
    """Test hc resume when no checkpoint exists."""
    learning_path = tmp_path / "learning.yaml"
    with open(learning_path, "w") as f:
        yaml.dump({}, f)
        
    exit_code = cli_main(["resume", "--path", str(learning_path)])
    captured = capsys.readouterr()
    
    assert exit_code == 0
    assert "No checkpoint found in learning.yaml" in captured.out
