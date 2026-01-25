import pytest
from pathlib import Path
from orchestrator.verification.integration import IntegrationVerifier, IntegrationResult

@pytest.fixture
def project_root(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root

@pytest.fixture
def verifier(project_root):
    return IntegrationVerifier(project_root)

def test_find_new_symbols_function(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    symbols = verifier.find_new_symbols(source_file)
    assert "my_func" in symbols
    assert len(symbols) == 1

def test_find_new_symbols_class(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("class MyClass:\n    pass\n")
    
    symbols = verifier.find_new_symbols(source_file)
    assert "MyClass" in symbols
    assert len(symbols) == 1

def test_find_new_symbols_nested_ignored(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def outer():\n    def inner():\n        pass\n")
    
    symbols = verifier.find_new_symbols(source_file)
    assert "outer" in symbols
    assert "inner" not in symbols
    assert len(symbols) == 1

def test_find_call_sites_import(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    caller_file = project_root / "caller.py"
    caller_file.write_text("from source import my_func\n")
    
    call_sites = verifier.find_call_sites("my_func", source_file)
    assert len(call_sites) == 1
    # Implementation returns relative path
    assert call_sites[0]["file"] == "caller.py"
    assert call_sites[0]["type"] == "import"

def test_find_call_sites_direct_call(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    caller_file = project_root / "caller.py"
    caller_file.write_text("my_func()\n")
    
    call_sites = verifier.find_call_sites("my_func", source_file)
    assert any("call" in cs["type"] for cs in call_sites)

def test_find_call_sites_none(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    # No other files
    call_sites = verifier.find_call_sites("my_func", source_file)
    assert len(call_sites) == 0

def test_verify_integration_connected(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    caller_file = project_root / "caller.py"
    caller_file.write_text("from source import my_func\nmy_func()\n")
    
    # Implementation takes List[Path]
    result = verifier.verify_integration([source_file])
    assert result.success is True
    assert len(result.connected) == 1
    assert result.connected[0]["symbol"] == "my_func"
    assert len(result.orphans) == 0

def test_verify_integration_orphan(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def my_func():\n    pass\n")
    
    # No callers
    result = verifier.verify_integration([source_file])
    assert result.success is False
    assert len(result.orphans) == 1
    assert result.orphans[0]["symbol"] == "my_func"
    assert "ORPHAN" in result.orphans[0]["issue"]

def test_verify_integration_mixed(verifier, project_root):
    source_file = project_root / "source.py"
    source_file.write_text("def used():\n    pass\ndef unused():\n    pass\n")
    
    caller_file = project_root / "caller.py"
    caller_file.write_text("from source import used\nused()\n")
    
    result = verifier.verify_integration([source_file])
    assert result.success is False
    # symbols are in the same file, so they are processed together
    symbols_connected = [c["symbol"] for c in result.connected]
    symbols_orphans = [o["symbol"] for o in result.orphans]
    
    assert "used" in symbols_connected
    assert "unused" in symbols_orphans

def test_integration_result_success():
    result = IntegrationResult(
        success=True,
        connected=[{"symbol": "test"}],
        orphans=[]
    )
    assert result.success is True

def test_integration_result_failure():
    result = IntegrationResult(
        success=False,
        connected=[],
        orphans=[{"symbol": "test", "issue": "ORPHAN"}]
    )
    assert result.success is False