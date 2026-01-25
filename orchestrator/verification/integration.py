import ast
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Any, Optional, Set

logger = logging.getLogger(__name__)

@dataclass
class IntegrationResult:
    """Result of integration verification."""
    success: bool
    connected: List[Dict[str, Any]] = field(default_factory=list)
    orphans: List[Dict[str, Any]] = field(default_factory=list)

class IntegrationVerifier:
    """Verify new code is integrated into execution path."""

    ENTRY_POINTS = [
        "orchestrator/cli.py",
        "orchestrator/api.py",
        "orchestrator/execution.py",
        "orchestrator/daemon/service.py",
        "orchestrator/main.py",
    ]

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self._import_graph_cache: Optional[Dict[str, List[str]]] = None
        self._reachable_files_cache: Optional[Set[str]] = None

    def find_new_symbols(self, file_path: Path) -> List[str]:
        """Extract function and class names from a file using AST."""
        symbols = []
        try:
            if not file_path.exists():
                return []
            content = file_path.read_text()
            tree = ast.parse(content)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    symbols.append(node.name)
        except Exception as e:
            logger.error(f"Error parsing {file_path}: {e}")
        return symbols

    def _get_module_path(self, file_path: Path) -> str:
        """Convert file path to python module path relative to project root."""
        try:
            relative_path = file_path.resolve().relative_to(self.project_root.resolve())
            module_path = str(relative_path.with_suffix("")).replace("/", ".")
            # Handle __init__.py files - they represent the package itself
            if module_path.endswith(".__init__"):
                module_path = module_path[:-9]
            return module_path
        except ValueError:
            return ""

    def find_call_sites(self, symbol: str, source_file: Path) -> List[Dict[str, Any]]:
        """Find where a symbol is imported and called."""
        call_sites = []
        module_path = self._get_module_path(source_file)
        
        for py_file in self.project_root.rglob("*.py"):
            # Skip the source file itself
            if py_file.resolve() == source_file.resolve():
                continue
            
            # Skip tests for integration check unless specifically asked
            if "tests/" in str(py_file) or "test_" in py_file.name:
                continue

            try:
                content = py_file.read_text()
                if symbol not in content:
                    continue
                    
                tree = ast.parse(content)
                rel_py_file = str(py_file.relative_to(self.project_root))
                
                for node in ast.walk(tree):
                    # Check for 'from module import symbol'
                    if isinstance(node, ast.ImportFrom):
                        if node.module and (node.module == module_path or module_path.endswith("." + node.module)):
                             for alias in node.names:
                                 if alias.name == symbol:
                                     call_sites.append({
                                         "file": rel_py_file,
                                         "type": "import",
                                         "line": node.lineno
                                     })

                    # Check for 'import module' and then module.symbol
                    if isinstance(node, ast.Attribute):
                        if node.attr == symbol:
                            # This is a bit simplistic, doesn't verify the base is the correct module
                            # but it's a good heuristic for "usage"
                            call_sites.append({
                                "file": rel_py_file,
                                "type": "attribute_access",
                                "line": node.lineno
                            })

                    # Check for direct calls or name usage
                    if isinstance(node, ast.Name):
                        if node.id == symbol and isinstance(node.ctx, ast.Load):
                            # Ensure we don't double count if it's already an attribute access
                            # We'll filter duplicates later if needed
                            call_sites.append({
                                "file": rel_py_file,
                                "type": "call/reference",
                                "line": node.lineno
                            })
                            
            except Exception as e:
                logger.debug(f"Could not parse {py_file} for call sites: {e}")
                continue
        
        # deduplicate by file and line
        unique_sites = []
        seen = set()
        for site in call_sites:
            key = (site["file"], site["line"])
            if key not in seen:
                unique_sites.append(site)
                seen.add(key)
                
        return unique_sites

    def _get_import_graph(self) -> Dict[str, List[str]]:
        """Build graph of file imports."""
        if self._import_graph_cache is not None:
            return self._import_graph_cache
            
        graph = {}
        for py_file in self.project_root.rglob("*.py"):
            rel_path = str(py_file.relative_to(self.project_root))
            imports = []
            try:
                tree = ast.parse(py_file.read_text())
                for node in ast.walk(tree):
                    target_mod = None
                    if isinstance(node, ast.ImportFrom):
                        target_mod = node.module
                    elif isinstance(node, ast.Import):
                        for alias in node.names:
                            target_mod = alias.name
                    
                    if target_mod:
                        # Convert module to potential rel path
                        mod_path = target_mod.replace('.', '/') + ".py"
                        imports.append(mod_path)
                        # Also check for package __init__
                        pkg_path = target_mod.replace('.', '/') + "/__init__.py"
                        imports.append(pkg_path)
            except:
                continue
            graph[rel_path] = imports
            
        self._import_graph_cache = graph
        return graph

    def _get_reachable_files_from_entry_points(self) -> Set[str]:
        """Find all files reachable from known entry points."""
        if self._reachable_files_cache is not None:
            return self._reachable_files_cache
            
        reachable = set()
        queue = []
        
        # Initial queue: existing entry points
        for ep in self.ENTRY_POINTS:
            if (self.project_root / ep).exists():
                reachable.add(ep)
                queue.append(ep)
        
        # We need an INVERTED import graph: what imports what
        # Or just use the import graph and traverse it
        import_graph = self._get_import_graph()
        
        # BFS
        while queue:
            current = queue.pop(0)
            # Find all files that are imported by 'current'
            targets = import_graph.get(current, [])
            for target in targets:
                if target not in reachable and (self.project_root / target).exists():
                    reachable.add(target)
                    queue.append(target)

        self._reachable_files_cache = reachable
        return reachable

    def is_reachable_from_entry(self, symbol: str, source_file: Path) -> bool:
        """Check if symbol is reachable from any entry point."""
        rel_source = str(source_file.relative_to(self.project_root))
        
        # 1. If the file itself is an entry point
        if rel_source in self.ENTRY_POINTS:
            return True
            
        # 2. Get files reachable from entry points
        reachable_files = self._get_reachable_files_from_entry_points()
        
        # 3. If source_file is reachable from entry points
        if rel_source in reachable_files:
            # Now we just need to know if the symbol is called within reachable paths
            # This is simplified: if the file is reachable, we assume its top-level symbols 
            # might be reachable if called.
            call_sites = self.find_call_sites(symbol, source_file)
            for site in call_sites:
                if site["file"] in reachable_files:
                    return True
                    
        return False

    def verify_integration(self, changed_files: List[Path]) -> IntegrationResult:
        """Verify all new symbols in changed files are integrated."""
        orphans = []
        connected = []

        for file_path in changed_files:
            if not file_path.suffix == ".py":
                continue
            
            # Resolve to absolute path if needed
            abs_path = file_path if file_path.is_absolute() else self.project_root / file_path
            
            symbols = self.find_new_symbols(abs_path)
            rel_path = str(abs_path.relative_to(self.project_root))

            for symbol in symbols:
                call_sites = self.find_call_sites(symbol, abs_path)

                if not call_sites:
                    # Check if it's an entry point itself
                    if rel_path in self.ENTRY_POINTS:
                        connected.append({
                            "symbol": symbol,
                            "file": rel_path,
                            "call_sites": [{"file": rel_path, "type": "entry_point", "line": 0}],
                            "reachable": True
                        })
                    else:
                        orphans.append({
                            "symbol": symbol,
                            "file": rel_path,
                            "issue": "ORPHAN - no call sites found"
                        })
                else:
                    reachable = self.is_reachable_from_entry(symbol, abs_path)
                    connected.append({
                        "symbol": symbol,
                        "file": rel_path,
                        "call_sites": call_sites,
                        "reachable": reachable
                    })

        return IntegrationResult(
            success=len(orphans) == 0,
            connected=connected,
            orphans=orphans
        )
