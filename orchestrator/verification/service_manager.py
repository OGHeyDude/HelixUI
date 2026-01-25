import subprocess
import signal
import os
import socket
import time
import logging
from typing import Optional
from dataclasses import dataclass

logger = logging.getLogger(__name__)

@dataclass
class ManagedService:
    name: str
    process: subprocess.Popen
    port: int
    pid: int

def find_free_port() -> int:
    """Find an available port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]

class ServiceManager:
    """Manages ephemeral services for verification.

    Usage:
        with ServiceManager() as sm:
            port = sm.start_service('api', ['python', '-m', 'http.server'])
            # verify endpoints on port
        # services auto-killed on exit
    """

    def __init__(self, startup_timeout: float = 10.0):
        self.services: dict[str, ManagedService] = {}
        self.startup_timeout = startup_timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.cleanup_all()
        return False

    def start_service(self, name: str, cmd: list[str], port: Optional[int] = None) -> int:
        """Start a service and return its port."""
        if port is None:
            port = find_free_port()

        # Replace PORT placeholder in command
        cmd = [arg.replace('{PORT}', str(port)) for arg in cmd]

        logger.info(f"Starting service {name} on port {port}: {cmd}")

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True  # Create new process group
        )

        self.services[name] = ManagedService(
            name=name,
            process=process,
            port=port,
            pid=process.pid
        )

        # Wait for service to be ready
        if not self._wait_for_port(port):
            self.stop_service(name)
            raise RuntimeError(f"Service {name} failed to start on port {port}")

        return port

    def _wait_for_port(self, port: int) -> bool:
        """Wait for a port to become available."""
        start = time.time()
        while time.time() - start < self.startup_timeout:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(1)
                    s.connect(('127.0.0.1', port))
                    return True
            except (socket.error, ConnectionRefusedError):
                time.sleep(0.1)
        return False

    def stop_service(self, name: str) -> None:
        """Stop a service and kill its process tree."""
        if name not in self.services:
            return

        service = self.services[name]
        logger.info(f"Stopping service {name} (pid={service.pid})")

        try:
            # Kill entire process group
            os.killpg(os.getpgid(service.pid), signal.SIGTERM)
            service.process.wait(timeout=5)
        except ProcessLookupError:
            pass  # Already dead
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(service.pid), signal.SIGKILL)
        except Exception as e:
            logger.warning(f"Error stopping {name}: {e}")

        del self.services[name]

    def cleanup_all(self) -> None:
        """Stop all services."""
        for name in list(self.services.keys()):
            self.stop_service(name)
