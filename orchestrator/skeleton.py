
import ast
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Any, Tuple
import yaml


@dataclass
class ImportInfo:
    """Represents a parsed import statement."""
    module: str  # The module being imported (e.g., 'os', 'pathlib')
    names: List[str] = field(default_factory=list)  # Names imported (empty for 'import X')
    is_relative: bool = False  # True for relative imports (from . import)
    level: int = 0  # Number of dots for relative imports


@dataclass
class ClassInfo:
    docstring: Optional[str] = None
    methods: List[str] = field(default_factory=list)
    is_public: bool = True  # Whether class name starts with _


@dataclass
class FunctionInfo:
    """Represents a function signature with visibility info."""
    signature: str
    is_public: bool = True
    decorators: List[str] = field(default_factory=list)


@dataclass
class TypeInfo:
    fields: List[str] = field(default_factory=list)


@dataclass
class ModuleInfo:
    path: str
    imports: List[str] = field(default_factory=list)
    parsed_imports: List[ImportInfo] = field(default_factory=list)
    classes: Dict[str, ClassInfo] = field(default_factory=dict)
    functions: List[str] = field(default_factory=list)
    function_details: List[FunctionInfo] = field(default_factory=list)
    types: Dict[str, TypeInfo] = field(default_factory=dict)

class SkeletonGenerator:
    """Generates a skeleton of the codebase for LLM context efficiency."""

    def __init__(self, root_path: Path):
        self.root_path = root_path
        self.modules: Dict[str, ModuleInfo] = {}
        self.types_registry: Dict[str, TypeInfo] = {}
        self.file_count = 0
        self.class_count = 0
        self.function_count = 0
        # Phase 3: Import graph tracking
        self.import_graph: Dict[str, Set[str]] = {}  # module -> set of imported modules
        # Phase 5: API surface tracking
        self.api_surface: Dict[str, Dict[str, List[str]]] = {}  # module -> {classes: [], functions: []}

    def scan(self, path: Optional[Path] = None) -> None:
        """Scan the codebase and build the skeleton."""
        target_path = path or self.root_path
        
        for root, _, files in os.walk(target_path):
            for file in files:
                if file.endswith(".py"):
                    file_path = Path(root) / file
                    self._process_file(file_path)

    def _process_file(self, file_path: Path) -> None:
        """Parse a single file and extract info."""
        try:
            content = file_path.read_text(encoding="utf-8")
            tree = ast.parse(content)
        except Exception:
            # Skip files that can't be parsed
            return

        self.file_count += 1
        module_name = self._get_module_name(file_path)
        info = self._extract_info(tree)
        info.path = str(file_path.relative_to(self.root_path))
        
        self.modules[module_name] = info
        
        # Merge types into global registry (simplification per ADR)
        for type_name, type_info in info.types.items():
            self.types_registry[type_name] = type_info

    def _get_module_name(self, file_path: Path) -> str:
        """Convert file path to dotted module name."""
        rel_path = file_path.relative_to(self.root_path)
        parts = list(rel_path.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts)

    def _extract_info(self, tree: ast.AST) -> ModuleInfo:
        """Extract structure from AST."""
        info = ModuleInfo(path="")

        if not hasattr(tree, 'body'):
            return info

        for node in tree.body:
            if isinstance(node, ast.Import):
                info.imports.append(ast.unparse(node))
                # Phase 3: Parse import statement
                for alias in node.names:
                    import_info = ImportInfo(
                        module=alias.name,
                        names=[],
                        is_relative=False,
                        level=0
                    )
                    info.parsed_imports.append(import_info)

            elif isinstance(node, ast.ImportFrom):
                info.imports.append(ast.unparse(node))
                # Phase 3: Parse from-import statement
                module = node.module or ""
                names = [alias.name for alias in node.names]
                import_info = ImportInfo(
                    module=module,
                    names=names,
                    is_relative=node.level > 0,
                    level=node.level
                )
                info.parsed_imports.append(import_info)

            elif isinstance(node, ast.ClassDef):
                self._process_class(node, info)

            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._process_function(node, info)

        return info

    def _process_class(self, node: ast.ClassDef, info: ModuleInfo) -> None:
        """Process a class definition."""
        # Phase 5: Check if public (not starting with _)
        is_public = not node.name.startswith("_")

        # Check if it's a dataclass
        is_dataclass = False
        decorators = []
        for dec in node.decorator_list:
            dec_name = self._get_decorator_name(dec)
            if dec_name:
                decorators.append(dec_name)
            if isinstance(dec, ast.Name) and dec.id == 'dataclass':
                is_dataclass = True
            elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == 'dataclass':
                is_dataclass = True
            # Check for dataclasses.dataclass
            elif isinstance(dec, ast.Attribute) and dec.attr == 'dataclass':
                is_dataclass = True

        if is_dataclass:
            type_info = TypeInfo()
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    annotation = ast.unparse(item.annotation)
                    type_info.fields.append(f"{item.target.id}: {annotation}")
            info.types[node.name] = type_info
            return

        # Regular class
        self.class_count += 1
        cls_info = ClassInfo()
        cls_info.docstring = ast.get_docstring(node)
        cls_info.is_public = is_public

        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Extract signature
                sig = self._format_signature(item)
                cls_info.methods.append(sig)

        info.classes[node.name] = cls_info

    def _get_decorator_name(self, dec: ast.AST) -> Optional[str]:
        """Extract decorator name from AST node."""
        if isinstance(dec, ast.Name):
            return dec.id
        elif isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name):
                return dec.func.id
            elif isinstance(dec.func, ast.Attribute):
                return dec.func.attr
        elif isinstance(dec, ast.Attribute):
            return dec.attr
        return None

    def _process_function(self, node: ast.FunctionDef, info: ModuleInfo) -> None:
        """Process a standalone function."""
        self.function_count += 1
        sig = self._format_signature(node)
        info.functions.append(sig)

        # Phase 5: Track function details for API surface
        is_public = not node.name.startswith("_")
        decorators = []
        for dec in node.decorator_list:
            dec_name = self._get_decorator_name(dec)
            if dec_name:
                decorators.append(dec_name)

        func_info = FunctionInfo(
            signature=sig,
            is_public=is_public,
            decorators=decorators
        )
        info.function_details.append(func_info)

    def _format_signature(self, node: ast.FunctionDef) -> str:
        """Format function node as string signature."""
        # We can construct a dummy function def with empty body and unparse it
        # But ast.unparse will print the whole function including body if we are not careful
        # Or we can just copy arguments and returns and reconstruct
        
        args = ast.unparse(node.args)
        returns = ""
        if node.returns:
            returns = f" -> {ast.unparse(node.returns)}"
        
        return f"{node.name}({args}){returns}"

    def _build_import_graph(self) -> Dict[str, List[str]]:
        """Phase 3: Build the import dependency graph between modules.

        Handles:
        - Absolute imports (import X, from X import Y)
        - Relative imports (from . import X, from .. import Y)
        - Prefix matching (orchestrator.hd matches hd in modules)
        """
        import_graph: Dict[str, Set[str]] = {}

        # Build a lookup for suffix matching: allows 'orchestrator.hd' to match 'hd'
        suffix_to_module: Dict[str, str] = {}
        for mod_name in self.modules:
            # Add all suffixes (e.g., for 'a.b.c', add 'c', 'b.c', 'a.b.c')
            parts = mod_name.split(".")
            for i in range(len(parts)):
                suffix = ".".join(parts[i:])
                # Prefer longer matches (more specific)
                if suffix not in suffix_to_module or len(mod_name) > len(suffix_to_module[suffix]):
                    suffix_to_module[suffix] = mod_name

        for mod_name, mod_info in self.modules.items():
            deps: Set[str] = set()
            current_package = ".".join(mod_name.split(".")[:-1]) if "." in mod_name else ""

            for imp_info in mod_info.parsed_imports:
                resolved_modules: List[str] = []

                if imp_info.is_relative:
                    # Handle relative imports (from . import X, from .. import Y)
                    if imp_info.level > 0:
                        parts = current_package.split(".") if current_package else []
                        up_levels = imp_info.level - 1
                        if up_levels <= len(parts):
                            base = ".".join(parts[:len(parts) - up_levels]) if parts else ""
                            if imp_info.module:
                                resolved_modules.append(f"{base}.{imp_info.module}" if base else imp_info.module)
                            else:
                                # from . import X - names could be submodules
                                for name in imp_info.names:
                                    resolved_modules.append(f"{base}.{name}" if base else name)
                else:
                    # Absolute import
                    resolved_modules.append(imp_info.module)
                    # Also check if any imported names are submodules
                    if imp_info.names:
                        for name in imp_info.names:
                            resolved_modules.append(f"{imp_info.module}.{name}")

                # Try to match against known modules
                for resolved in resolved_modules:
                    if not resolved:
                        continue

                    matched_mod = None

                    # Direct match
                    if resolved in self.modules:
                        matched_mod = resolved
                    # Suffix match (e.g., 'orchestrator.hd.scanner' matches 'hd.scanner')
                    elif resolved in suffix_to_module:
                        matched_mod = suffix_to_module[resolved]
                    else:
                        # Try progressively shorter suffixes of the import
                        resolved_parts = resolved.split(".")
                        for i in range(len(resolved_parts)):
                            suffix = ".".join(resolved_parts[i:])
                            if suffix in suffix_to_module:
                                matched_mod = suffix_to_module[suffix]
                                break

                    if matched_mod and matched_mod != mod_name:
                        deps.add(matched_mod)

            if deps:
                import_graph[mod_name] = deps

        # Convert sets to sorted lists for consistent output
        return {k: sorted(v) for k, v in import_graph.items() if v}

    def _build_api_surface(self) -> Dict[str, Dict[str, List[str]]]:
        """Phase 5: Extract public API surface (classes and functions not starting with _)."""
        api_surface: Dict[str, Dict[str, List[str]]] = {}

        for mod_name, mod_info in self.modules.items():
            public_classes = []
            public_functions = []

            # Get public classes
            for cls_name, cls_info in mod_info.classes.items():
                if cls_info.is_public:
                    # Include public methods
                    public_methods = [m for m in cls_info.methods if not m.split("(")[0].startswith("_")]
                    public_classes.append({
                        "name": cls_name,
                        "methods": public_methods
                    })

            # Get public functions
            for func_info in mod_info.function_details:
                if func_info.is_public:
                    entry = {"signature": func_info.signature}
                    # Include notable decorators (api, export, public, etc.)
                    api_decorators = [d for d in func_info.decorators
                                     if d.lower() in ("api", "export", "public", "endpoint", "route", "get", "post", "put", "delete")]
                    if api_decorators:
                        entry["decorators"] = api_decorators
                    public_functions.append(entry)

            # Also include public types (dataclasses)
            public_types = [name for name in mod_info.types.keys() if not name.startswith("_")]

            if public_classes or public_functions or public_types:
                api_surface[mod_name] = {}
                if public_classes:
                    api_surface[mod_name]["classes"] = public_classes
                if public_functions:
                    api_surface[mod_name]["functions"] = public_functions
                if public_types:
                    api_surface[mod_name]["types"] = public_types

        return api_surface

    def to_yaml(self) -> str:
        """Generate YAML output with import graph and API surface."""

        # Phase 3: Build proper import graph
        import_graph = self._build_import_graph()

        # Phase 5: Build API surface
        api_surface = self._build_api_surface()

        output = {
            "metadata": {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "stats": {
                    "files": self.file_count,
                    "classes": self.class_count,
                    "functions": self.function_count
                }
            },
            "modules": {},
            "types": {},
            "import_graph": import_graph,
            "api_surface": api_surface
        }

        # Format modules
        for name, info in sorted(self.modules.items()):
            mod_dict = {
                "path": info.path,
                "imports": info.imports,
            }

            if info.classes:
                mod_dict["classes"] = {}
                for cls_name, cls_info in info.classes.items():
                    cls_dict = {"methods": cls_info.methods}
                    if cls_info.docstring:
                        cls_dict["docstring"] = cls_info.docstring
                    mod_dict["classes"][cls_name] = cls_dict

            if info.functions:
                mod_dict["functions"] = info.functions

            output["modules"][name] = mod_dict

        # Format types
        for name, info in sorted(self.types_registry.items()):
            output["types"][name] = {"fields": info.fields}

        return yaml.dump(output, sort_keys=False, width=1000)

