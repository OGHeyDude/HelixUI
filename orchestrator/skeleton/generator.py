"""
Skeleton Generator

AST-based extraction of code structure. Parses Python source files and extracts:
- Module structure
- Class definitions with methods
- Function signatures
- Type definitions
- Import/dependency graph

Implements ADR-012 generation process:
    Source Files → AST Parser → Pruner → Normalizer → SKELETON.yaml
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set


@dataclass
class FunctionSignature:
    """Represents a function signature without implementation."""
    name: str
    params: str  # e.g., "items: List[Item], tax: float = 0.0"
    return_type: Optional[str] = None
    docstring: Optional[str] = None
    is_async: bool = False


@dataclass
class ClassDefinition:
    """Represents a class structure without method bodies."""
    name: str
    docstring: Optional[str] = None
    bases: List[str] = field(default_factory=list)
    methods: List[FunctionSignature] = field(default_factory=list)
    attributes: List[str] = field(default_factory=list)


@dataclass
class ModuleDefinition:
    """Represents a module's exported structure."""
    path: str  # e.g., "orchestrator/execution.py"
    module_name: str  # e.g., "orchestrator.execution"
    imports: List[str] = field(default_factory=list)
    classes: List[ClassDefinition] = field(default_factory=list)
    functions: List[FunctionSignature] = field(default_factory=list)
    docstring: Optional[str] = None


@dataclass
class SkeletonData:
    """Complete skeleton representation."""
    modules: Dict[str, ModuleDefinition] = field(default_factory=dict)
    types: Dict[str, Dict] = field(default_factory=dict)  # Type definitions
    dependencies: Dict[str, List[str]] = field(default_factory=dict)  # Module graph
    metadata: Dict[str, any] = field(default_factory=dict)

    def to_dict(self) -> Dict:
        """Convert SkeletonData to dictionary for serialization."""
        from dataclasses import asdict
        return asdict(self)

    def save(self, path: Path) -> None:
        """Save skeleton to YAML file."""
        from orchestrator.skeleton.parser import SkeletonParser

        skeleton_dict = self.to_dict()
        SkeletonParser.to_yaml(skeleton_dict, path)


class SkeletonGenerator:
    """
    Generates codebase skeletons from Python source files.

    Process:
    1. Walk directory tree
    2. Parse Python files with AST
    3. Extract signatures (prune bodies)
    4. Build dependency graph
    5. Serialize to SKELETON.yaml
    """

    def __init__(self, exclude_patterns: Optional[List[str]] = None):
        """
        Initialize generator.

        Args:
            exclude_patterns: Glob patterns to exclude (e.g., ["tests/*", "*.pyc"])
        """
        self.exclude_patterns = exclude_patterns or [
            "tests/*",
            "test_*",
            "__pycache__/*",
            "*.pyc",
            ".venv/*",
            "venv/*",
        ]

    def generate(self, path: Path, root_module: Optional[str] = None) -> SkeletonData:
        """
        Generate skeleton for a directory.

        Args:
            path: Directory to scan
            root_module: Root module name (e.g., "orchestrator")

        Returns:
            SkeletonData with complete structure
        """
        # TODO: Implement AST-based extraction
        raise NotImplementedError("AST extraction pending")

    def scan_directory(self, directory: str) -> Dict:
        """
        Walk directory tree and generate skeleton for all Python files.

        Args:
            directory: Path to directory to scan

        Returns:
            Hierarchical dictionary with all modules:
            {
                'root': directory,
                'modules': {
                    'path/to/file.py': {extracted structure},
                    ...
                },
                'errors': [list of files that failed to parse],
                'total_files': count,
                'successful_files': count
            }

        Example:
            >>> gen = SkeletonGenerator()
            >>> result = gen.scan_directory('orchestrator/')
            >>> print(f"Scanned {result['total_files']} files")
        """
        import fnmatch

        directory_path = Path(directory)

        if not directory_path.exists():
            raise FileNotFoundError(f"Directory not found: {directory}")

        if not directory_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {directory}")

        result = {
            'root': str(directory_path.resolve()),
            'modules': {},
            'errors': [],
            'total_files': 0,
            'successful_files': 0
        }

        # Walk directory tree
        for py_file in directory_path.rglob('*.py'):
            # Convert to relative path for pattern matching
            relative_path = py_file.relative_to(directory_path)

            # Check if file matches any exclude pattern
            excluded = False
            for pattern in self.exclude_patterns:
                if fnmatch.fnmatch(str(relative_path), pattern):
                    excluded = True
                    break

            if excluded:
                continue

            result['total_files'] += 1

            # Generate skeleton for this file
            try:
                file_skeleton = self.generate_from_ast(str(py_file))

                # Check if there was an error in the structure
                if 'error' in file_skeleton:
                    result['errors'].append({
                        'file': str(relative_path),
                        'error': file_skeleton['error']
                    })
                else:
                    result['successful_files'] += 1

                # Store using relative path as key
                result['modules'][str(relative_path)] = file_skeleton

            except (FileNotFoundError, SyntaxError) as e:
                result['errors'].append({
                    'file': str(relative_path),
                    'error': str(e)
                })

        return result

    def generate_from_ast(self, file_path: str) -> Dict:
        """
        Parse a Python file and extract its structure using AST.

        Args:
            file_path: Path to the Python file (as string)

        Returns:
            Dict with extracted structure containing:
                - classes: List of class definitions
                - functions: List of function signatures
                - imports: List of import statements
                - module_docstring: Module-level docstring

        Raises:
            FileNotFoundError: If file doesn't exist
            SyntaxError: If file has invalid Python syntax
        """
        try:
            path = Path(file_path)

            # Read file content
            if not path.exists():
                raise FileNotFoundError(f"File not found: {file_path}")

            source = path.read_text(encoding='utf-8')

            # Parse AST
            tree = ast.parse(source, filename=str(path))

            # Extract structure
            result = {
                'file_path': file_path,
                'classes': [],
                'functions': [],
                'imports': [],
                'module_docstring': ast.get_docstring(tree),
            }

            # Walk through AST nodes
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    result['classes'].append(self._extract_class_info(node))
                elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                    # Only include top-level functions
                    if node.col_offset == 0:
                        result['functions'].append(self._extract_function_info(node))
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    result['imports'].append(self._extract_import_info(node))

            return result

        except FileNotFoundError:
            raise
        except SyntaxError as e:
            raise SyntaxError(f"Invalid Python syntax in {file_path}: {e}")
        except Exception as e:
            # Graceful error handling for other issues
            return {
                'file_path': file_path,
                'error': str(e),
                'classes': [],
                'functions': [],
                'imports': [],
                'module_docstring': None,
            }

    def _extract_class_info(self, node: ast.ClassDef) -> Dict:
        """Extract class information from AST node."""
        methods = []
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(self._extract_function_info(item))

        return {
            'name': node.name,
            'bases': [self._get_name(base) for base in node.bases],
            'methods': methods,
            'docstring': ast.get_docstring(node),
        }

    def _extract_function_info(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> Dict:
        """Extract function signature information from AST node."""
        params = []
        for arg in node.args.args:
            param_str = arg.arg
            if arg.annotation:
                param_str += f": {self._get_annotation(arg.annotation)}"
            params.append(param_str)

        # Handle defaults
        defaults = node.args.defaults
        if defaults:
            num_defaults = len(defaults)
            for i, default in enumerate(defaults):
                param_idx = len(params) - num_defaults + i
                if param_idx < len(params):
                    params[param_idx] += f" = {ast.unparse(default)}"

        return {
            'name': node.name,
            'params': ', '.join(params),
            'return_type': self._get_annotation(node.returns) if node.returns else None,
            'docstring': ast.get_docstring(node),
            'is_async': isinstance(node, ast.AsyncFunctionDef),
        }

    def _extract_import_info(self, node: ast.Import | ast.ImportFrom) -> str:
        """Extract import statement as string."""
        if isinstance(node, ast.Import):
            return ', '.join(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            names = ', '.join(alias.name for alias in node.names)
            return f"{module}: {names}" if module else names
        return ''

    def _get_name(self, node: ast.expr) -> str:
        """Get name from AST expression node."""
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Attribute):
            return ast.unparse(node)
        return ast.unparse(node)

    def _get_annotation(self, node: ast.expr) -> str:
        """Get type annotation as string."""
        return ast.unparse(node)

    def _parse_file(self, file_path: Path) -> ModuleDefinition:
        """Parse a single Python file into ModuleDefinition."""
        # TODO: Implement AST parsing
        raise NotImplementedError("File parsing pending")

    def _extract_class(self, node: ast.ClassDef) -> ClassDefinition:
        """Extract class structure from AST node."""
        # TODO: Implement class extraction
        raise NotImplementedError("Class extraction pending")

    def _extract_function(self, node: ast.FunctionDef) -> FunctionSignature:
        """Extract function signature from AST node."""
        # TODO: Implement function extraction
        raise NotImplementedError("Function extraction pending")

    def _build_dependency_graph(self, modules: Dict[str, ModuleDefinition]) -> Dict[str, List[str]]:
        """Build module dependency graph from imports."""
        # TODO: Implement dependency graph construction
        raise NotImplementedError("Dependency graph pending")
