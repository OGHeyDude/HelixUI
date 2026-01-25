import pytest
import json
from pathlib import Path
from unittest.mock import patch, MagicMock
from orchestrator.runners.vitest_runner import VitestRunner
from orchestrator.runners.base import TestStatus

def test_vitest_runner_find_config_vitest_ts(tmp_path):
    runner = VitestRunner()
    config_file = tmp_path / "vitest.config.ts"
    config_file.touch()
    
    found = runner._find_config(tmp_path)
    assert found == config_file

def test_vitest_runner_find_config_tsconfig(tmp_path):
    runner = VitestRunner()
    tsconfig = tmp_path / "tsconfig.json"
    tsconfig.touch()
    
    found = runner._find_config(tmp_path)
    assert found == tsconfig

def test_vitest_runner_load_tsconfig_valid(tmp_path):
    runner = VitestRunner()
    tsconfig = tmp_path / "tsconfig.json"
    content = {"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}
    tsconfig.write_text(json.dumps(content))
    
    data = runner._load_tsconfig(tsconfig)
    assert data == content

def test_vitest_runner_load_tsconfig_invalid(tmp_path):
    runner = VitestRunner()
    tsconfig = tmp_path / "tsconfig.json"
    tsconfig.write_text("{ invalid json }")
    
    with pytest.raises(ValueError, match="Malformed tsconfig.json"):
        runner._load_tsconfig(tsconfig)

def test_vitest_runner_run_tests_with_malformed_tsconfig(tmp_path):
    runner = VitestRunner()
    tsconfig = tmp_path / "tsconfig.json"
    tsconfig.write_text("{ invalid json }")
    test_file = tmp_path / "test.ts"
    test_file.touch()
    
    result = runner.run_tests(str(test_file), working_dir=tmp_path)
    
    assert result.status == TestStatus.ERROR
    assert "Malformed tsconfig.json" in result.error_message

@patch("subprocess.Popen")
def test_vitest_runner_uses_config_flag(mock_popen, tmp_path):
    runner = VitestRunner()
    config_file = tmp_path / "vitest.config.ts"
    config_file.touch()
    test_file = tmp_path / "test.ts"
    test_file.touch()
    
    # Mock return value
    mock_process = MagicMock()
    mock_process.communicate.return_value = ('{"success": true}', '')
    mock_process.returncode = 0
    mock_popen.return_value = mock_process
    
    runner.run_tests(str(test_file), working_dir=tmp_path)
    
    # Check if --config was passed
    args, _ = mock_popen.call_args
    cmd = args[0]
    assert "--config" in cmd
    assert str(config_file) in cmd

@patch("subprocess.Popen")
def test_vitest_runner_logs_tsconfig_detection(mock_popen, tmp_path):
    runner = VitestRunner()
    tsconfig = tmp_path / "tsconfig.json"
    tsconfig.write_text('{"compilerOptions": {}}')
    test_file = tmp_path / "test.ts"
    test_file.touch()
    
    mock_process = MagicMock()
    mock_process.communicate.return_value = ('{"success": true}', '')
    mock_process.returncode = 0
    mock_popen.return_value = mock_process
    
    runner.run_tests(str(test_file), working_dir=tmp_path)
    
    # Verify it didn't add --config for tsconfig
    args, _ = mock_popen.call_args
    cmd = args[0]
    assert "--config" not in cmd