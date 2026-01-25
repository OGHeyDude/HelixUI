import os
import time
import pytest
from unittest.mock import MagicMock
from orchestrator.daemon.watcher import NorthstarWatcher

def test_watcher_stores_attributes():
    callback = lambda x: None
    watcher = NorthstarWatcher("NORTHSTAR.md", callback, debounce_interval=0.5)
    assert watcher.file_path == "NORTHSTAR.md"
    assert watcher.callback == callback
    assert watcher.debounce_interval == 0.5

def test_watcher_triggers_callback_on_modification(tmp_path):
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("initial")
    
    called_with = []
    def callback(path):
        called_with.append(path)
        
    watcher = NorthstarWatcher(str(northstar), callback, debounce_interval=0.01)
    watcher.start()
    
    try:
        time.sleep(0.05)
        northstar.write_text("updated")
        time.sleep(0.1)
        
        assert len(called_with) > 0
        assert called_with[0] == str(northstar)
    finally:
        watcher.stop()

def test_watcher_debounce_multiple_writes(tmp_path):
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("initial")
    
    callback = MagicMock()
    watcher = NorthstarWatcher(str(northstar), callback, debounce_interval=0.2)
    watcher.start()
    
    try:
        time.sleep(0.05)
        # Sequence of rapid writes
        for i in range(5):
            northstar.write_text(f"change {i}")
            time.sleep(0.02)
            
        # Should be debounced
        time.sleep(0.1)
        assert callback.call_count == 0
        
        # Wait for debounce interval to pass
        time.sleep(0.3)
        assert callback.call_count == 1
    finally:
        watcher.stop()

def test_watcher_handles_missing_file_then_creation(tmp_path):
    northstar = tmp_path / "NOT_HERE.md"
    callback = MagicMock()
    watcher = NorthstarWatcher(str(northstar), callback, debounce_interval=0.01)
    watcher.start()
    
    try:
        time.sleep(0.05)
        northstar.write_text("created")
        time.sleep(0.1)
        assert callback.called
    finally:
        watcher.stop()

def test_watcher_can_be_stopped(tmp_path):
    northstar = tmp_path / "NORTHSTAR.md"
    northstar.write_text("initial")
    callback = MagicMock()
    watcher = NorthstarWatcher(str(northstar), callback, debounce_interval=0.01)
    
    watcher.start()
    watcher.stop()
    
    time.sleep(0.05)
    northstar.write_text("modified after stop")
    time.sleep(0.1)
    
    assert not callback.called