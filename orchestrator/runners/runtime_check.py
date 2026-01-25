import shutil
import subprocess
from functools import lru_cache
from typing import Optional, Dict

class RuntimeCheckError(Exception):
    """Exception raised for runtime check failures."""
    pass

class RuntimeChecker:
    """Checks for necessary runtime tools like Node, npm, and Vitest."""

    @staticmethod
    @lru_cache(maxsize=1)
    def check_node() -> str:
        """Verify node binary is in PATH."""
        node_path = shutil.which("node")
        if not node_path:
            raise RuntimeCheckError("Node.js binary not found in PATH.")
        return node_path

    @staticmethod
    @lru_cache(maxsize=1)
    def check_npm() -> str:
        """Verify npm binary is in PATH."""
        npm_path = shutil.which("npm")
        if not npm_path:
            raise RuntimeCheckError("npm binary not found in PATH.")
        return npm_path

    @staticmethod
    @lru_cache(maxsize=1)
    def check_npx() -> str:
        """Verify npx binary is in PATH."""
        npx_path = shutil.which("npx")
        if not npx_path:
            raise RuntimeCheckError("npx binary not found in PATH.")
        return npx_path

    @staticmethod
    @lru_cache(maxsize=1)
    def check_vitest() -> str:
        """Verify vitest is resolvable via npx."""
        # Ensure npx is available first
        RuntimeChecker.check_npx()
        
        try:
            # We use npx to check if vitest is available. 
            # This works even if it's only in local node_modules.
            result = subprocess.run(
                ["npx", "vitest", "--version"],
                capture_output=True,
                text=True,
                check=True
            )
            return result.stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError, Exception) as e:
            raise RuntimeCheckError(f"Vitest check failed: {str(e)}")

    @classmethod
    def check_all(cls) -> Dict[str, str]:
        """Perform all runtime checks and return results."""
        results = {}
        results["node"] = cls.check_node()
        results["npm"] = cls.check_npm()
        results["npx"] = cls.check_npx()
        results["vitest"] = cls.check_vitest()
        return results

if __name__ == "__main__":
    try:
        print("Checking runtime requirements...")
        checks = RuntimeChecker.check_all()
        for tool, version_or_path in checks.items():
            print(f"  - {tool}: {version_or_path}")
        print("All checks passed.")
    except RuntimeCheckError as e:
        print(f"Runtime check failed: {e}")
        exit(1)
