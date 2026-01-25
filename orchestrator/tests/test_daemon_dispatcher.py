import pytest
from unittest.mock import MagicMock
from orchestrator.daemon.dispatcher import Dispatcher, DispatchStatus


@pytest.fixture
def mock_circuit_breaker():
    """Mock circuit breaker that always allows dispatch."""
    cb = MagicMock()
    cb.should_pause.return_value = (False, None)
    return cb


def test_phase_go_triggers_execution_pipeline(mock_circuit_breaker):
    """Verify that a GO status from planning triggers the execution loop pipeline."""
    mock_orch = MagicMock()
    mock_orch.plan_phase.return_value = {"status": "GO", "task_count": 5}
    mock_exec_loop = MagicMock()

    # Initialize dispatcher with mocked circuit breaker to ensure dispatch proceeds
    dispatcher = Dispatcher(
        planning_orchestrator=mock_orch,
        execution_loop=mock_exec_loop,
        circuit_breaker=mock_circuit_breaker,
    )
    
    activation = {"type": "phase", "description": "core_logic_refactor"}
    status = dispatcher.dispatch(activation)
    
    # Assertions
    assert status == "dispatched"
    assert mock_exec_loop.run_pipeline.called is True
    mock_exec_loop.run_pipeline.assert_called_once_with("core_logic_refactor")

def test_phase_blocked_prevents_pipeline_execution(mock_circuit_breaker):
    """Verify that a BLOCKED status does NOT trigger the execution loop pipeline."""
    mock_orch = MagicMock()
    mock_orch.plan_phase.return_value = {"status": "BLOCKED", "reason": "Incomplete specification"}
    mock_exec_loop = MagicMock()

    dispatcher = Dispatcher(
        planning_orchestrator=mock_orch,
        execution_loop=mock_exec_loop,
        circuit_breaker=mock_circuit_breaker,
    )
    
    activation = {"type": "phase", "description": "ui_redesign"}
    dispatcher.dispatch(activation)
    
    # Assertions
    assert mock_exec_loop.run_pipeline.called is False
    
    # Verify the history record shows it was blocked
    record = list(dispatcher.history.values())[0]
    assert "Phase blocked" in record.response

def test_phase_dispatch_record_contains_pipeline_info(mock_circuit_breaker):
    """Verify the dispatch record response mentions the pipeline trigger on GO."""
    mock_orch = MagicMock()
    mock_orch.plan_phase.return_value = {"status": "GO", "task_count": 3}
    mock_exec_loop = MagicMock()

    dispatcher = Dispatcher(
        planning_orchestrator=mock_orch,
        execution_loop=mock_exec_loop,
        circuit_breaker=mock_circuit_breaker,
    )

    activation = {"type": "phase", "description": "api_integration"}
    dispatcher.dispatch(activation)

    record = list(dispatcher.history.values())[0]
    assert "Pipeline triggered" in record.response
    assert "3 tasks" in record.response


# =============================================================================
# HOTFIX Handler Tests (ADR-006)
# =============================================================================

def test_hotfix_handler_registered(mock_circuit_breaker):
    """Verify 'hotfix' type routes to _handle_hotfix handler."""
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)
    assert "hotfix" in dispatcher._handlers
    assert dispatcher._handlers["hotfix"] == dispatcher._handle_hotfix


def test_hotfix_extract_files_from_description():
    """Test _extract_hotfix_files parses --file arguments from description."""
    dispatcher = Dispatcher()

    # Single file
    files = dispatcher._extract_hotfix_files(
        "Fix typo --file ui/button.tsx",
        ""
    )
    assert files == ["ui/button.tsx"]

    # Multiple files
    files = dispatcher._extract_hotfix_files(
        "Fix typos --file ui/button.tsx --file ui/form.tsx",
        ""
    )
    assert files == ["ui/button.tsx", "ui/form.tsx"]


def test_hotfix_extract_files_from_source_document(tmp_path):
    """Test _extract_hotfix_files reads Files: section from linked doc."""
    source_file = tmp_path / "HOTFIX-001.md"
    source_file.write_text("""
# HOTFIX-001: Fix typos

Files: ui/button.tsx, ui/form.tsx

## Description
Fix minor typos in button labels.
""")

    dispatcher = Dispatcher()
    files = dispatcher._extract_hotfix_files("Fix typos", str(source_file))
    assert files == ["ui/button.tsx", "ui/form.tsx"]


def test_hotfix_extract_files_bullet_list(tmp_path):
    """Test _extract_hotfix_files reads bullet list format from linked doc."""
    source_file = tmp_path / "HOTFIX-002.md"
    source_file.write_text("""
# HOTFIX-002: Cleanup

Files:
- src/utils.py
- src/helpers.py

## Description
Cleanup unused imports.
""")

    dispatcher = Dispatcher()
    files = dispatcher._extract_hotfix_files("Cleanup", str(source_file))
    assert files == ["src/utils.py", "src/helpers.py"]


def test_hotfix_fails_without_files(mock_circuit_breaker):
    """Verify hotfix dispatch fails when no files are specified."""
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)

    activation = {"type": "hotfix", "description": "Fix something"}
    status = dispatcher.dispatch(activation)

    assert status == "failed"
    record = list(dispatcher.history.values())[0]
    assert "HOTFIX requires file(s)" in record.error


def test_hotfix_e2e_detector_to_dispatcher(mock_circuit_breaker):
    """End-to-end test: Detector detects HOTFIX, Dispatcher routes correctly.

    This verifies the complete flow from NORTHSTAR pattern to hotfix handler.
    """
    from orchestrator.daemon.detector import ActivationDetector

    # Simulate NORTHSTAR content with hotfix activation
    northstar_content = """
# NORTHSTAR

## Activated Work
- [ ] HOTFIX: Fix typo in README --file README.md
- [x] Already completed task
"""

    # Step 1: Detector should find the hotfix
    detector = ActivationDetector()
    activations = detector.detect(northstar_content)

    assert len(activations) == 1
    assert activations[0]["type"] == "hotfix"
    assert "--file README.md" in activations[0]["description"]

    # Step 2: Dispatcher should recognize it and route to hotfix handler
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)
    assert "hotfix" in dispatcher._handlers

    # Verify files are extracted correctly
    files = dispatcher._extract_hotfix_files(
        activations[0]["description"],
        ""  # No linked source file
    )
    assert files == ["README.md"]


# =============================================================================
# DOC Task Handler Tests (Doc-Writer Fast Track)
# =============================================================================

def test_doc_handler_registered(mock_circuit_breaker):
    """Verify 'doc' type routes to _handle_doc_task handler."""
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)
    assert "doc" in dispatcher._handlers
    assert dispatcher._handlers["doc"] == dispatcher._handle_doc_task


def test_is_doc_task_with_doc_prefix():
    """Test _is_doc_task detects DOC: prefix in description."""
    dispatcher = Dispatcher()

    activation = {"description": "DOC: Update wiki for feature X", "target_file": ""}
    assert dispatcher._is_doc_task(activation) is True

    # Case insensitive
    activation = {"description": "doc: update wiki", "target_file": ""}
    assert dispatcher._is_doc_task(activation) is True


def test_is_doc_task_with_wiki_target():
    """Test _is_doc_task detects wiki/ target paths."""
    dispatcher = Dispatcher()

    activation = {"description": "Update memory docs", "target_file": "wiki/architecture/memory-bank.md"}
    assert dispatcher._is_doc_task(activation) is True


def test_is_doc_task_with_prompts_target():
    """Test _is_doc_task detects .claude/prompts/ target paths."""
    dispatcher = Dispatcher()

    activation = {"description": "Update skill", "target_file": ".claude/prompts/skills/tt.md"}
    assert dispatcher._is_doc_task(activation) is True


def test_is_doc_task_with_docs_target():
    """Test _is_doc_task detects docs/ target paths."""
    dispatcher = Dispatcher()

    activation = {"description": "Update README", "target_file": "docs/getting-started.md"}
    assert dispatcher._is_doc_task(activation) is True


def test_is_doc_task_with_markdown_target():
    """Test _is_doc_task detects .md targets (excluding ADRs)."""
    dispatcher = Dispatcher()

    # Regular markdown should be doc task
    activation = {"description": "Update README", "target_file": "README.md"}
    assert dispatcher._is_doc_task(activation) is True

    # ADRs should NOT be doc tasks
    activation = {"description": "Create ADR", "target_file": "ADRs/ADR-001.md"}
    assert dispatcher._is_doc_task(activation) is False

    # UserStories should NOT be doc tasks
    activation = {"description": "Create story", "target_file": "UserStories/US-001.md"}
    assert dispatcher._is_doc_task(activation) is False


def test_is_doc_task_false_for_code():
    """Test _is_doc_task returns False for code files."""
    dispatcher = Dispatcher()

    activation = {"description": "Fix bug", "target_file": "src/main.py"}
    assert dispatcher._is_doc_task(activation) is False

    activation = {"description": "Add feature", "target_file": "lib/utils.ts"}
    assert dispatcher._is_doc_task(activation) is False


def test_task_routes_to_doc_handler(mock_circuit_breaker):
    """Verify task-type activation with doc target routes to doc handler."""
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)

    # Mock _handle_doc_task to track if it's called
    call_tracker = {"called": False}
    original_handler = dispatcher._handle_doc_task

    def tracking_handler(activation, record):
        call_tracker["called"] = True

    dispatcher._handle_doc_task = tracking_handler

    activation = {
        "type": "task",
        "description": "Update wiki page",
        "target_file": "wiki/test.md"
    }
    dispatcher.dispatch(activation)

    assert call_tracker["called"] is True


def test_doc_task_explicit_type_routes_correctly(mock_circuit_breaker):
    """Verify explicit type='doc' routes to doc handler."""
    dispatcher = Dispatcher(circuit_breaker=mock_circuit_breaker)

    call_tracker = {"called": False}

    def tracking_handler(activation, record):
        call_tracker["called"] = True

    # Must update both the method and the handlers dict
    dispatcher._handle_doc_task = tracking_handler
    dispatcher._handlers["doc"] = tracking_handler

    activation = {
        "type": "doc",
        "description": "Write documentation",
        "target_file": "wiki/test.md"
    }
    dispatcher.dispatch(activation)

    assert call_tracker["called"] is True


def test_is_doc_task_with_source_file():
    """Test _is_doc_task detects doc paths via source_file (NORTHSTAR link)."""
    dispatcher = Dispatcher()

    # Wiki source file
    activation = {"description": "Update docs", "source_file": "wiki/architecture/page.md"}
    assert dispatcher._is_doc_task(activation) is True

    # Prompts source file
    activation = {"description": "Update skill", "source_file": ".claude/prompts/skills/tt.md"}
    assert dispatcher._is_doc_task(activation) is True

    # docs/ source file
    activation = {"description": "Update readme", "source_file": "docs/getting-started.md"}
    assert dispatcher._is_doc_task(activation) is True

    # ADR source file should NOT be doc task (it's a decision record)
    activation = {"description": "Implement feature", "source_file": "ADRs/ADR-001.md"}
    assert dispatcher._is_doc_task(activation) is False