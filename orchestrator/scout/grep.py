import subprocess
import shutil
from typing import List, Dict, Any, Optional

class GrepScout:
    """A scout that leverages ripgrep (rg) to search for patterns in the codebase."""
    
    def __init__(self, binary_path: Optional[str] = None):
        """
        Initialize the scout.
        
        Args:
            binary_path: Optional explicit path to the ripgrep binary.
                         Defaults to searching the system PATH.
        """
        self._rg_path = binary_path or shutil.which("rg")

    def is_available(self) -> bool:
        """Verify if the ripgrep binary is accessible on the system."""
        return self._rg_path is not None

    def search(self, pattern: str, path: str) -> List[Dict[str, Any]]:
        """
        Execute a search using ripgrep and return structured results.
        
        Args:
            pattern: The regex pattern to search for.
            path: The file or directory path to search within.
            
        Returns:
            A list of dictionaries with 'file', 'line', and 'content' keys.
        """
        if not self.is_available():
            return []

        # --line-number: show 1-based line numbers
        # --no-heading: output one line per match (no file groupings)
        # --with-filename: ensure filename is always included in output
        # --color never: disable ANSI color codes for reliable parsing
        # --: treat subsequent arguments as positional (protects against patterns starting with -)
        cmd = [
            self._rg_path, 
            "--line-number", 
            "--no-heading", 
            "--with-filename", 
            "--color", "never", 
            "--", 
            pattern, 
            path
        ]
        
        try:
            # ripgrep returns 0 on success, 1 if no matches found, 2 on fatal error.
            # We use check=False to handle return code 1 gracefully.
            process = subprocess.run(
                cmd, 
                capture_output=True, 
                text=True, 
                check=False,
                errors='replace'  # Handle files with non-UTF-8 encoding
            )
            
            if process.returncode == 2:
                return []
                
            return self._parse_output(process.stdout)
        except (subprocess.SubprocessError, OSError):
            return []

    def _parse_output(self, raw_output: str) -> List[Dict[str, Any]]:
        """Parses ripgrep's standard output into structured dictionaries."""
        results = []
        for line in raw_output.splitlines():
            if not line:
                continue
            
            # Expected format: <filename>:<line_number>:<content>
            # We split on the first two colons only.
            parts = line.split(":", 2)
            if len(parts) == 3:
                filename, line_num, content = parts
                try:
                    results.append({
                        "file": filename,
                        "line": int(line_num),
                        "content": content
                    })
                except ValueError:
                    # Skip lines that do not have a valid integer for the line number
                    continue
        return results