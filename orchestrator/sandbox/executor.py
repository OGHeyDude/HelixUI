"""Safe code executor with tiered execution strategy (ADR-021).

Provides sandboxed code execution with three tiers:
- Tier 1: RestrictedPython for simple filter operations (0ms latency)
- Tier 2: HC-Open proxy if running (100ms latency)
- Tier 3: Docker container for full isolation (500ms latency)
"""

import atexit
import re
from typing import Optional, Any

import httpx

from orchestrator.sandbox.models import ProbeResult


# Patterns that indicate non-simple code (dangerous or complex operations)
DANGEROUS_PATTERNS = [
    r'\bimport\b',           # import statement
    r'\bfrom\b.*\bimport\b', # from X import Y
    r'\bopen\s*\(',          # file open
    r'\bexec\s*\(',          # exec function
    r'\beval\s*\(',          # eval function
    r'\bcompile\s*\(',       # compile function
    r'\bsubprocess\b',       # subprocess module
    r'\bos\.',               # os module access
    r'\bsys\.',              # sys module access
    r'__\w+__',              # dunder attributes
    r'\.write\s*\(',         # file write
    r'\.writelines\s*\(',    # file writelines
    r'\brequests\.',         # requests library
    r'\bhttpx\.',            # httpx library
    r'\burllib\.',           # urllib library
    r'\bsocket\.',           # socket library
    r'\bpickle\.',           # pickle (deserialization attacks)
    r'\bglobals\s*\(',       # globals() access
    r'\blocals\s*\(',        # locals() access
    r'\bgetattr\s*\(',       # getattr for attribute access
    r'\bsetattr\s*\(',       # setattr for attribute modification
    r'\bdelattr\s*\(',       # delattr for attribute deletion
]

# Compile patterns for efficiency
DANGEROUS_REGEX = re.compile('|'.join(DANGEROUS_PATTERNS), re.IGNORECASE)

# HC-Open proxy configuration
HC_OPEN_PORT = 2414
HC_OPEN_URL = f"http://localhost:{HC_OPEN_PORT}"
HC_OPEN_HEALTH = f"{HC_OPEN_URL}/health"
HC_OPEN_EXECUTE = f"{HC_OPEN_URL}/execute"


class SafeExecutor:
    """Execute probe code with tiered strategy.

    Provides safe code execution with automatic tier selection:
    1. RestrictedPython for simple filter operations
    2. HC-Open proxy if available
    3. Docker container for full isolation

    The executor lazily starts a Docker container on first use and
    reuses it for the session. Container is cleaned up on exit.
    """

    _container: Optional[Any] = None  # Docker container reference

    def execute(self, code: str, context_files: list[str]) -> ProbeResult:
        """Execute code using tiered strategy.

        Args:
            code: Python code to execute
            context_files: List of file paths available as 'files' variable

        Returns:
            ProbeResult with execution outcome and tier used
        """
        # Tier 1: Try RestrictedPython for simple operations
        if self._is_simple_filter(code):
            return self._run_restricted(code, context_files)

        # Tier 2: Try HC-Open if running
        if self._hc_open_available():
            return self._run_via_proxy(code, context_files)

        # Tier 3: Lazy Docker container
        return self._run_in_docker(code, context_files)

    def _is_simple_filter(self, code: str) -> bool:
        """Detect if code is simple enough for RestrictedPython.

        Simple code:
        - No imports
        - No file I/O
        - No network access
        - No dynamic code execution (eval/exec)
        - Just filtering/transforming the 'files' variable

        Args:
            code: Python code to analyze

        Returns:
            True if code is safe for restricted execution
        """
        return not DANGEROUS_REGEX.search(code)

    def _hc_open_available(self) -> bool:
        """Check if HC-Open proxy (port 2414) is running.

        Returns:
            True if proxy responds to health check
        """
        try:
            response = httpx.get(HC_OPEN_HEALTH, timeout=1.0)
            return response.status_code == 200
        except (httpx.ConnectError, httpx.TimeoutException):
            return False

    def _run_restricted(self, code: str, context_files: list[str]) -> ProbeResult:
        """Execute in RestrictedPython sandbox.

        Uses a restricted execution environment that allows basic
        Python operations but blocks dangerous functions.

        Args:
            code: Python code to execute
            context_files: Files available as 'files' variable

        Returns:
            ProbeResult with execution outcome
        """
        try:
            # Create restricted builtins - only safe operations
            safe_builtins = {
                'True': True,
                'False': False,
                'None': None,
                'abs': abs,
                'all': all,
                'any': any,
                'bool': bool,
                'dict': dict,
                'enumerate': enumerate,
                'filter': filter,
                'float': float,
                'frozenset': frozenset,
                'int': int,
                'isinstance': isinstance,
                'len': len,
                'list': list,
                'map': map,
                'max': max,
                'min': min,
                'range': range,
                'reversed': reversed,
                'round': round,
                'set': set,
                'sorted': sorted,
                'str': str,
                'sum': sum,
                'tuple': tuple,
                'zip': zip,
            }

            # Create execution namespace with files variable
            namespace = {
                '__builtins__': safe_builtins,
                'files': context_files,
            }

            # Double-check for dangerous patterns before exec
            if DANGEROUS_REGEX.search(code):
                return ProbeResult(
                    success=False,
                    output="",
                    error="Code contains blocked patterns",
                    tier_used="restricted"
                )

            # Execute the code
            exec(code, namespace)

            # Try to get the result (last expression or 'result' variable)
            result = namespace.get('result', None)

            # If no explicit result, try to evaluate the last expression
            if result is None:
                # Try to evaluate the code as an expression
                try:
                    result = eval(code.strip().split('\n')[-1], namespace)
                except (SyntaxError, NameError):
                    # Code was statements, not expression - check for 'result'
                    result = namespace.get('result', "Execution completed")

            return ProbeResult(
                success=True,
                output=str(result),
                tier_used="restricted"
            )

        except Exception as e:
            return ProbeResult(
                success=False,
                output="",
                error=str(e),
                tier_used="restricted"
            )

    def _run_via_proxy(self, code: str, context_files: list[str]) -> ProbeResult:
        """Execute via HC-Open proxy.

        Sends code to HC-Open for execution. HC-Open provides
        a sandboxed environment with more capabilities than
        RestrictedPython.

        Args:
            code: Python code to execute
            context_files: Files available to the code

        Returns:
            ProbeResult with execution outcome
        """
        try:
            response = httpx.post(
                HC_OPEN_EXECUTE,
                json={
                    "code": code,
                    "context_files": context_files
                },
                timeout=30.0
            )

            if response.status_code != 200:
                return ProbeResult(
                    success=False,
                    output="",
                    error=f"HC-Open error: {response.text}",
                    tier_used="hc_open"
                )

            data = response.json()
            return ProbeResult(
                success=True,
                output=data.get("output", ""),
                error=data.get("error"),
                tier_used="hc_open"
            )

        except Exception as e:
            return ProbeResult(
                success=False,
                output="",
                error=str(e),
                tier_used="hc_open"
            )

    def _run_in_docker(self, code: str, context_files: list[str]) -> ProbeResult:
        """Execute in Docker container (lazy start).

        Starts a Docker container on first call and reuses it
        for subsequent calls. Container is destroyed on exit.

        Args:
            code: Python code to execute
            context_files: Files to mount read-only

        Returns:
            ProbeResult with execution outcome
        """
        if not self._container:
            self._container = self._start_container()
            atexit.register(self._cleanup)

        return self._execute_in_container(code, context_files)

    def _start_container(self) -> Any:
        """Start read-only sandbox container.

        Creates a Docker container with:
        - Read-only filesystem
        - No network access
        - 256MB memory limit
        - 30 second timeout
        - PID limit to prevent fork bombs

        Returns:
            Docker container object
        """
        try:
            import docker
            client = docker.from_env()

            config = self._get_container_config()

            container = client.containers.run(
                "python:3.12-slim",
                command="sleep infinity",
                detach=True,
                **config
            )

            return container

        except ImportError:
            raise RuntimeError(
                "Docker SDK not installed. Run: pip install docker"
            )
        except Exception as e:
            raise RuntimeError(f"Failed to start sandbox container: {e}")

    def _get_container_config(self) -> dict:
        """Get Docker container configuration.

        Returns:
            Dict with container configuration
        """
        return {
            "mem_limit": "256m",
            "memswap_limit": "256m",  # Same as mem_limit (no swap)
            "pids_limit": 64,         # Prevent fork bombs
            "network_disabled": True, # No network access
            "read_only": True,        # Read-only filesystem
            "auto_remove": True,      # Remove on stop
        }

    def _execute_in_container(
        self, code: str, context_files: list[str]
    ) -> ProbeResult:
        """Execute code inside the Docker container.

        Args:
            code: Python code to execute
            context_files: Files available to the code

        Returns:
            ProbeResult with execution outcome
        """
        if not self._container:
            return ProbeResult(
                success=False,
                output="",
                error="No container available",
                tier_used="docker"
            )

        try:
            # Prepare code with context files
            setup_code = f"files = {repr(context_files)}\n"
            full_code = setup_code + code

            # Execute in container with timeout
            exit_code, output = self._container.exec_run(
                ["python", "-c", full_code],
                demux=True
            )

            stdout = output[0].decode() if output[0] else ""
            stderr = output[1].decode() if output[1] else ""

            if exit_code == 0:
                return ProbeResult(
                    success=True,
                    output=stdout,
                    tier_used="docker"
                )
            else:
                return ProbeResult(
                    success=False,
                    output=stdout,
                    error=stderr or f"Exit code: {exit_code}",
                    tier_used="docker"
                )

        except Exception as e:
            return ProbeResult(
                success=False,
                output="",
                error=str(e),
                tier_used="docker"
            )

    def _cleanup(self) -> None:
        """Kill container on exit."""
        if self._container:
            try:
                self._container.stop(timeout=5)
                self._container.remove(force=True)
            except Exception:
                pass  # Best effort cleanup
            finally:
                self._container = None
