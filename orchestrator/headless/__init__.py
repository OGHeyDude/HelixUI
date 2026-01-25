"""
Headless Factory module per ADR-013.

Provides file-driven execution without CLI interaction.
"""
from .specs import (
    ExecutionStatus,
    NextAction,
    TaskCounts,
    TestResults,
    ExecutionError,
    ExecutionSummary,
    LockFileContent,
    SUMMARY_JSON_SCHEMA,
    LOCK_JSON_SCHEMA,
    LOCK_FILE_PATH,
    SUMMARY_FILE_PATH,
    DEFAULT_LOCK_STALE_MINS,
    DEFAULT_HARD_TIMEOUT_MINS,
    DEFAULT_STAGE_TIMEOUT_MINS,
)
from .summary import SummaryManager, generate_execution_id, iso_timestamp
from .locking import NorthstarLock, LockAlreadyExistsError
from .timeout import ExecutionTimeout, TimeoutError

__all__ = [
    # Specs
    "ExecutionStatus",
    "NextAction",
    "TaskCounts",
    "TestResults",
    "ExecutionError",
    "ExecutionSummary",
    "LockFileContent",
    "SUMMARY_JSON_SCHEMA",
    "LOCK_JSON_SCHEMA",
    "LOCK_FILE_PATH",
    "SUMMARY_FILE_PATH",
    "DEFAULT_LOCK_STALE_MINS",
    "DEFAULT_HARD_TIMEOUT_MINS",
    "DEFAULT_STAGE_TIMEOUT_MINS",
    # Summary
    "SummaryManager",
    "generate_execution_id",
    "iso_timestamp",
    # Locking
    "NorthstarLock",
    "LockAlreadyExistsError",
    # Timeout
    "ExecutionTimeout",
    "TimeoutError",
]
