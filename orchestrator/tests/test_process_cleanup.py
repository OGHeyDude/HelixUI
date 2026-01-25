import os
import signal
import subprocess
import time
import pytest
from orchestrator.headless.timeout import cleanup_process_tree

def test_cleanup_process_tree():
    """Test that cleanup_process_tree kills parent and children."""
    if os.name == 'nt':
        pytest.skip("Test designed for POSIX")

    # This script spawns a child that sleeps
    script = """
import subprocess
import time
import sys
import os

# Create a child process
p = subprocess.Popen(['sleep', '60'])
print(p.pid)
sys.stdout.flush()

# Keep parent alive
time.sleep(60)
"""
    
    # Start the parent process in a new process group
    process = subprocess.Popen(
        ['python3', '-c', script],
        stdout=subprocess.PIPE,
        text=True,
        preexec_fn=os.setsid
    )
    
    # Read child PID from parent's stdout
    child_pid_line = process.stdout.readline().strip()
    if not child_pid_line.isdigit():
        # Clean up if something went wrong
        process.terminate()
        pytest.fail(f"Expected child PID, got: {child_pid_line}")
        
    child_pid = int(child_pid_line)
    parent_pid = process.pid
    
    # Verify both are running
    try:
        os.kill(parent_pid, 0)
        os.kill(child_pid, 0)
    except ProcessLookupError:
        pytest.fail("Processes should be running")
    
    # Kill process tree
    cleanup_process_tree(parent_pid, timeout=1.0)
    
    # Reap the parent process (since we are its parent)
    try:
        process.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        pass
    
    # Wait a bit for OS to clean up the grandchild
    time.sleep(0.5)
    
    # Verify parent is gone
    with pytest.raises(ProcessLookupError):
        os.kill(parent_pid, 0)
    
    # Verify grandchild is gone
    # Note: grandchild might still be a zombie if its parent (parent_pid) 
    # didn't reap it before dying, but since we killed the whole process group,
    # it should be re-parented to init (PID 1) which will reap it.
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)

def test_cleanup_process_tree_sigkill():
    """Test that cleanup_process_tree falls back to SIGKILL."""
    if os.name == 'nt':
        pytest.skip("Test designed for POSIX")

    # Script that ignores SIGTERM
    script = """
import signal
import time
import sys
import os

def handler(signum, frame):
    # Ignore SIGTERM
    pass

signal.signal(signal.SIGTERM, handler)
print("READY")
sys.stdout.flush()

# Keep alive
try:
    time.sleep(60)
except BaseException:
    pass
"""
    
    process = subprocess.Popen(
        ['python3', '-c', script],
        stdout=subprocess.PIPE,
        text=True,
        preexec_fn=os.setsid
    )
    
    line = process.stdout.readline().strip()
    if line != "READY":
        process.terminate()
        pytest.fail(f"Expected READY, got: {line}")
        
    pid = process.pid
    
    # Kill process tree with short timeout
    cleanup_process_tree(pid, timeout=0.1)
    
    # Reap
    try:
        process.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        pass
        
    time.sleep(0.5)
    
    # Verify it's gone
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
