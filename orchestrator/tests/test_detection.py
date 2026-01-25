import pytest
import json
from pathlib import Path
from orchestrator.runners.detection import (
    detect_language, 
    Language, 
    RunnerType, 
    detect_from_extension,
    detect_from_package_json,
    detect_from_config_files
)

def test_detect_python_from_extension():
    info = detect_from_extension("test.py")
    assert info.language == Language.PYTHON
    assert info.runner_hint == RunnerType.PYTEST
    assert info.confidence == 0.9

def test_detect_typescript_from_extension():
    info = detect_from_extension("src/component.ts")
    assert info.language == Language.TYPESCRIPT
    assert info.runner_hint == RunnerType.VITEST
    assert info.confidence == 0.7

def test_detect_vitest_from_package_json(tmp_path):
    pkg_json = tmp_path / "package.json"
    pkg_json.write_text(json.dumps({
        "scripts": {
            "test": "vitest"
        }
    }))
    
    info = detect_from_package_json(tmp_path)
    assert info.language == Language.TYPESCRIPT
    assert info.runner_hint == RunnerType.VITEST
    assert info.confidence == 0.95

def test_detect_jest_from_package_json(tmp_path):
    pkg_json = tmp_path / "package.json"
    pkg_json.write_text(json.dumps({
        "scripts": {
            "test": "jest"
        }
    }))
    
    info = detect_from_package_json(tmp_path)
    assert info.language == Language.TYPESCRIPT
    assert info.runner_hint == RunnerType.JEST
    assert info.confidence == 0.95

def test_detect_vitest_from_config_file(tmp_path):
    (tmp_path / "vitest.config.ts").write_text("")
    
    info = detect_from_config_files(tmp_path)
    assert info.language == Language.TYPESCRIPT
    assert info.runner_hint == RunnerType.VITEST
    assert info.confidence == 0.9

def test_fallback_to_vitest_for_ts():
    # When no package.json or config, it should still guess Vitest from .ts extension
    info = detect_language("test.ts")
    assert info.language == Language.TYPESCRIPT
    assert info.runner_hint == RunnerType.VITEST
    assert "extension" in info.source

def test_unknown_extension():
    info = detect_language("README.md")
    assert info.language == Language.UNKNOWN
    assert info.runner_hint == RunnerType.UNKNOWN
    assert info.confidence == 0.0
