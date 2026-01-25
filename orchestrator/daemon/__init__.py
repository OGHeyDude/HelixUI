"""Daemon module for NORTHSTAR watcher and automatic execution."""
from orchestrator.daemon.watcher import NorthstarWatcher
from orchestrator.daemon.detector import ActivationDetector
from orchestrator.daemon.dispatcher import Dispatcher
from orchestrator.daemon.state import StateManager
from orchestrator.daemon.service import DaemonService
from orchestrator.daemon.atomic_write import atomic_write_json
from orchestrator.daemon.dispatch_state import DispatchState

__all__ = [
    "NorthstarWatcher",
    "ActivationDetector",
    "Dispatcher",
    "StateManager",
    "DaemonService",
    "atomic_write_json",
    "DispatchState",
]
