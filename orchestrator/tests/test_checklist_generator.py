import pytest
from orchestrator.verification.checklist import ChecklistGenerator
from orchestrator.models.verification import ClaimSet, VerifiableClaim

def test_checklist_generator_output():
    claims = [
        VerifiableClaim(
            claim_type="file_exists",
            description="Implementation file exists",
            verification={"path": "src/main.py"}
        ),
        VerifiableClaim(
            claim_type="test_passes",
            description="Tests pass",
            verification={"command": "pytest tests/test_main.py"}
        ),
        VerifiableClaim(
            claim_type="function_exists",
            description="Verify function exists",
            verification={"path": "src/main.py", "symbol": "my_function"}
        )
    ]
    claim_set = ClaimSet(claims=claims, source_task="T1")
    
    generator = ChecklistGenerator()
    output = generator.generate(claim_set)
    
    assert "# Verification Checklist" in output
    assert "Task: T1" in output
    assert "Claims to Verify (3 total)" in output
    
    # Check claim 1
    assert "- [ ] **1.** Verify file exists: `src/main.py`" in output
    assert "Path: `src/main.py`" in output
    
    # Check claim 2
    assert "- [ ] **2.** Run tests and verify they pass: `pytest tests/test_main.py`" in output
    
    # Check claim 3
    assert "- [ ] **3.** Verify function/class exists: `src/main.py:my_function`" in output
    assert "Symbol: `my_function`" in output
    
    assert "## Instructions" in output
    assert "Mark VERIFIED" in output
