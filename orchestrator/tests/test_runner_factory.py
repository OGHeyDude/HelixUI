import pytest
from pathlib import Path
from orchestrator.runners.factory import get_runner, UnsupportedLanguageError, RunnerFactory
from orchestrator.runners.pytest_runner import PytestRunner
from orchestrator.runners.vitest_runner import VitestRunner

def test_get_pytest_runner():
    runner = get_runner("test_file.py")
    assert isinstance(runner, PytestRunner)
    assert runner.name == "pytest"

def test_get_vitest_runner_ts():
    runner = get_runner("test_file.ts")
    assert isinstance(runner, VitestRunner)
    assert runner.name == "vitest"

def test_get_vitest_runner_js():
    runner = get_runner("test_file.js")
    assert isinstance(runner, VitestRunner)
    assert runner.name == "vitest"

def test_unsupported_language():
    with pytest.raises(UnsupportedLanguageError):
        get_runner("test_file.txt")

def test_factory_caches_instances():
    factory = RunnerFactory()
    runner1 = factory.get_runner("test1.py")
    runner2 = factory.get_runner("test2.py")
    assert runner1 is runner2
    
    runner3 = factory.get_runner("test1.ts")
    runner4 = factory.get_runner("test2.ts")
    assert runner3 is runner4
    assert runner1 is not runner3
