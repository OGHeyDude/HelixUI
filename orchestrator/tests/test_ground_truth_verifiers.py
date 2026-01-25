import pytest
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch
from datetime import datetime
from orchestrator.verification.ground_truth import GroundTruthVerifier
from orchestrator.models.verification import VerifiableClaim, WitnessArtifact, ClaimType

@pytest.fixture
def verifier(tmp_path):
    return GroundTruthVerifier(worktree_path=tmp_path)

def test_verify_file_exists_success(verifier, tmp_path):
    # Setup
    test_file = tmp_path / "test.py"
    test_file.write_text("print('hello')")
    
    # Execute
    success, witness = verifier.verify_file_exists(Path("test.py"))
    
    # Verify
    assert success is True
    assert "print('hello')" in witness.captured_output
    assert witness.exit_code == 0
    assert "test.py" in witness.command_run
    assert ".exists()" in witness.command_run

def test_verify_file_exists_missing(verifier):
    # Execute
    success, witness = verifier.verify_file_exists(Path("missing.py"))
    
    # Verify
    assert success is False
    assert "FileNotFoundError" in witness.captured_output
    assert witness.exit_code == 1

def test_verify_lines_changed_exact(verifier, tmp_path):
    # Mock git diff --stat output
    mock_output = "test.py | 10 ++++++++++\n"
    
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout=mock_output,
            returncode=0
        )
        
        success, witness = verifier.verify_lines_changed(Path("test.py"), expected_added=10, expected_removed=0)
        
        assert success is True
        assert witness.exit_code == 0
        assert "10" in witness.captured_output

def test_verify_lines_changed_tolerance(verifier, tmp_path):
    # 10 expected, 11 actual (within 20% tolerance: 10 * 0.2 = 2, so 8-12 is OK)
    mock_output = "test.py | 11 +++++++++++\n"
    
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout=mock_output,
            returncode=0
        )
        
        success, witness = verifier.verify_lines_changed(Path("test.py"), expected_added=10, expected_removed=0)
        
        assert success is True

def test_verify_lines_changed_fail(verifier, tmp_path):
    # 10 expected, 15 actual (outside 20% tolerance)
    mock_output = "test.py | 15 +++++++++++++++\n"
    
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout=mock_output,
            returncode=0
        )
        
        success, witness = verifier.verify_lines_changed(Path("test.py"), expected_added=10, expected_removed=0)
        
        assert success is False

def test_verify_test_passes_success(verifier):
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout="collected 1 item\n. [100%]\n1 passed",
            stderr="",
            returncode=0
        )
        
        success, witness = verifier.verify_test_passes("pytest test_file.py")
        
        assert success is True
        assert "1 passed" in witness.captured_output
        assert witness.exit_code == 0

def test_verify_test_passes_failure(verifier):
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            stdout="collected 1 item\nF [100%]\n1 failed",
            stderr="",
            returncode=1
        )
        
        success, witness = verifier.verify_test_passes("pytest test_file.py")
        
        assert success is False
        assert "1 failed" in witness.captured_output
        assert witness.exit_code == 1

def test_verify_function_exists_found(verifier, tmp_path):
    test_file = tmp_path / "app.py"
    test_file.write_text("\n\ndef my_func(a, b):\n    return a + b\n")
    
    success, witness = verifier.verify_function_exists("app.py:my_func")
    
    assert success is True
    assert "Found 'my_func' at line 3" in witness.captured_output
    assert witness.exit_code == 0

def test_verify_function_exists_missing(verifier, tmp_path):
    test_file = tmp_path / "app.py"
    test_file.write_text("def other_func(): pass")
    
    success, witness = verifier.verify_function_exists("app.py:my_func")
    
    assert success is False
    assert "not found" in witness.captured_output.lower()
    assert witness.exit_code == 1

def test_witness_artifact_valid():
    witness = WitnessArtifact(
        timestamp=datetime.now(),
        command_run="ls",
        captured_output="file1.txt\nfile2.txt\nfile3.txt",
        artifact_type="stdout",
        exit_code=0
    )
    assert witness.is_valid() is True

def test_witness_artifact_invalid_vague():
    witness = WitnessArtifact(
        timestamp=datetime.now(),
        command_run="check_status",
        captured_output="It looks good to me.",
        artifact_type="stdout",
        exit_code=0
    )
    assert witness.is_valid() is False
    
    witness_short = WitnessArtifact(
        timestamp=datetime.now(),
        command_run="short",
        captured_output="ok",
        artifact_type="stdout",
        exit_code=0
    )
    assert witness_short.is_valid() is False

def test_ground_truth_verifier_dispatch(verifier, tmp_path):
    # Test dispatch to verify_file_exists
    test_file = tmp_path / "dispatch.py"
    test_file.write_text("test")
    
    claim = VerifiableClaim(
        claim_type=ClaimType.FILE_EXISTS,
        description="Check file",
        target="dispatch.py"
    )
    
    success, witness = verifier.verify(claim)
    assert success is True
    assert "dispatch.py" in witness.command_run
