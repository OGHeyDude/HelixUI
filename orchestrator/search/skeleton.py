"""SKELETON.yaml search functionality.

Searches the codebase skeleton for modules matching keywords
to find similar patterns during self-healing retries (ADR-015).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

# Maximum results to return
MAX_RESULTS = 10


@dataclass
class ModuleRef:
    """Reference to a module in the skeleton."""

    path: str
    description: str
    functions: Optional[list[str]] = None


@dataclass
class CodeReference:
    """Reference to code with file location and summary."""

    file: str
    line: int = 0
    summary: str = ""
    description: str = ""


@dataclass
class SkeletonData:
    """Parsed skeleton data."""

    modules: dict[str, Any] = field(default_factory=dict)
    types: dict[str, Any] = field(default_factory=dict)
    dependencies: dict[str, list[str]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


class SkeletonSearcher:
    """Searches SKELETON.yaml for modules matching keywords.

    Used by the Self-Healing Pipeline (ADR-015) to find similar
    code patterns when tasks fail. The skeleton provides a
    compressed view of the codebase structure.
    """

    def __init__(
        self,
        skeleton_path: Optional[Path] = None,
    ) -> None:
        """Initialize the skeleton searcher.

        Args:
            skeleton_path: Path to SKELETON.yaml.
                          Defaults to .claude/PM/SSoT/SKELETON.yaml
        """
        self.skeleton_path = skeleton_path or Path(".claude/PM/SSoT/SKELETON.yaml")
        self._cache: Optional[SkeletonData] = None

    def load_skeleton(self) -> SkeletonData:
        """Load and parse SKELETON.yaml.

        Returns:
            SkeletonData with modules, types, and dependencies.
            Returns empty SkeletonData if file doesn't exist.
        """
        if self._cache is not None:
            return self._cache

        if not self.skeleton_path.exists():
            self._cache = SkeletonData()
            return self._cache

        try:
            content = self.skeleton_path.read_text(encoding="utf-8")
            data = yaml.safe_load(content) or {}
        except (OSError, yaml.YAMLError):
            self._cache = SkeletonData()
            return self._cache

        self._cache = SkeletonData(
            modules=data.get("modules", {}),
            types=data.get("types", {}),
            dependencies=data.get("dependencies", {}),
            metadata=data.get("metadata", {}),
        )
        return self._cache

    def find_by_keywords(self, keywords: list[str]) -> list[ModuleRef]:
        """Search skeleton for modules matching keywords.

        Searches module names, paths, class names, function names,
        and docstrings for keyword matches.

        Args:
            keywords: List of keywords to search for.

        Returns:
            List of ModuleRef matching the keywords, sorted by relevance.
        """
        skeleton = self.load_skeleton()
        if not skeleton.modules:
            return []

        keywords_lower = [kw.lower() for kw in keywords if kw]
        if not keywords_lower:
            return []

        results: list[tuple[int, ModuleRef]] = []

        for module_name, module_data in skeleton.modules.items():
            score = self._score_module(module_name, module_data, keywords_lower)
            if score > 0:
                ref = self._build_module_ref(module_name, module_data)
                results.append((score, ref))

        # Sort by score descending
        results.sort(key=lambda x: x[0], reverse=True)
        return [ref for _, ref in results[:MAX_RESULTS]]

    def find_similar_patterns(self, task_description: str) -> list[CodeReference]:
        """Find similar modules based on task description.

        Extracts concepts from the task description and finds
        modules with similar patterns.

        Args:
            task_description: Description of the task.

        Returns:
            List of CodeReference to similar code.
        """
        # Extract concepts from task description
        concepts = self._extract_concepts(task_description)
        if not concepts:
            return []

        # Find matching modules
        module_refs = self.find_by_keywords(concepts)

        # Convert to CodeReferences
        references: list[CodeReference] = []
        for ref in module_refs[:MAX_RESULTS]:
            code_ref = CodeReference(
                file=ref.path,
                line=1,  # Line 1 since we don't have exact locations
                summary=ref.description[:100] if len(ref.description) > 100 else ref.description,
                description=ref.description,
            )
            references.append(code_ref)

        return references

    def _score_module(
        self,
        module_name: str,
        module_data: dict[str, Any],
        keywords: list[str],
    ) -> int:
        """Score a module based on keyword matches.

        Higher scores for matches in more important fields.

        Args:
            module_name: Dotted module name (e.g., "orchestrator.search").
            module_data: Module data from skeleton.
            keywords: Keywords to match (lowercase).

        Returns:
            Score (0 if no matches).
        """
        score = 0
        module_name_lower = module_name.lower()

        # Score module name matches (highest weight)
        for kw in keywords:
            if kw in module_name_lower:
                score += 10

        # Score path matches
        path = module_data.get("path", "").lower()
        for kw in keywords:
            if kw in path:
                score += 5

        # Score class names and docstrings
        classes = module_data.get("classes", {})
        for class_name, class_data in classes.items():
            class_name_lower = class_name.lower()
            for kw in keywords:
                if kw in class_name_lower:
                    score += 8

            docstring = (class_data.get("docstring") or "").lower()
            for kw in keywords:
                if kw in docstring:
                    score += 3

            # Score method names
            methods = class_data.get("methods", [])
            for method in methods:
                method_lower = method.lower()
                for kw in keywords:
                    if kw in method_lower:
                        score += 2

        # Score function names
        functions = module_data.get("functions", [])
        for func in functions:
            func_str = self._normalize_function(func)
            func_lower = func_str.lower()
            for kw in keywords:
                if kw in func_lower:
                    score += 4

        return score

    def _build_module_ref(
        self,
        module_name: str,
        module_data: dict[str, Any],
    ) -> ModuleRef:
        """Build a ModuleRef from module data.

        Args:
            module_name: Dotted module name.
            module_data: Module data from skeleton.

        Returns:
            ModuleRef with path, description, and functions.
        """
        path = module_data.get("path", module_name.replace(".", "/") + ".py")

        # Build description from classes and their docstrings
        description_parts: list[str] = []
        classes = module_data.get("classes", {})
        for class_name, class_data in list(classes.items())[:3]:  # Top 3 classes
            docstring = class_data.get("docstring")
            if docstring:
                # First line of docstring
                first_line = docstring.split("\n")[0].strip()
                description_parts.append(f"{class_name}: {first_line}")
            else:
                description_parts.append(class_name)

        description = "; ".join(description_parts) if description_parts else module_name

        # Collect function names
        functions = module_data.get("functions", [])
        # Normalize and extract just function names from signatures
        func_names = [
            self._extract_func_name(self._normalize_function(f))
            for f in functions[:10]
        ]

        return ModuleRef(
            path=path,
            description=description,
            functions=func_names if func_names else None,
        )

    def _normalize_function(self, func: Any) -> str:
        """Normalize a function entry from YAML.

        The skeleton YAML may have functions as strings or dicts
        (if YAML parsed colons as key-value pairs).

        Args:
            func: Function entry (str or dict).

        Returns:
            String representation of the function signature.
        """
        if isinstance(func, str):
            return func
        if isinstance(func, dict):
            # YAML parsed "foo(bar: int)" as {"foo(bar": "int)"}
            # Reconstruct the signature
            parts = []
            for k, v in func.items():
                parts.append(f"{k}: {v}")
            return ", ".join(parts)
        return str(func)

    def _extract_func_name(self, signature: str) -> str:
        """Extract function name from signature string.

        Args:
            signature: Function signature like "foo(bar: int) -> str".

        Returns:
            Just the function name "foo".
        """
        # Match function name before the opening paren
        match = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)", signature)
        return match.group(1) if match else signature

    def _extract_concepts(self, text: str) -> list[str]:
        """Extract technical concepts from text for searching.

        Args:
            text: Task description or error message.

        Returns:
            List of concept keywords.
        """
        # Normalize
        normalized = text.lower()
        normalized = re.sub(r"[_\-./\\:;,(){}[\]\"'`]", " ", normalized)

        # Common non-technical words to filter
        stop_words = {
            "a", "an", "the", "is", "are", "was", "were", "be", "been",
            "have", "has", "had", "do", "does", "did", "will", "would",
            "could", "should", "may", "might", "must", "can", "need",
            "to", "of", "in", "for", "on", "with", "at", "by", "from",
            "as", "into", "through", "during", "before", "after",
            "and", "but", "if", "or", "because", "until", "while",
            "this", "that", "these", "those", "it", "its", "i", "you",
            "we", "they", "what", "which", "who", "how", "when", "where",
            "implement", "create", "add", "update", "fix", "change",
            "make", "new", "use", "using", "get", "set", "like",
        }

        words = normalized.split()

        # Filter and collect unique concepts
        concepts: list[str] = []
        seen: set[str] = set()

        for word in words:
            if len(word) < 3:
                continue
            if word.isdigit():
                continue
            if word in stop_words:
                continue
            if word in seen:
                continue

            seen.add(word)
            concepts.append(word)

        return concepts[:15]  # Limit to 15 concepts
