"""
SKELETON.yaml Schema Definition

Defines the canonical structure for SKELETON.yaml output.
Used for validation and documentation.

Schema follows ADR-012 specification:

```yaml
# Auto-generated codebase skeleton
# Last updated: 2026-01-15T14:30:00Z
# Files: 45 | Classes: 23 | Functions: 187

modules:
  orchestrator:
    path: orchestrator/
    docstring: "Main orchestration module..."
    imports:
      - pathlib.Path
      - dataclasses.dataclass

    classes:
      ExecutionLoop:
        docstring: "Main execution loop for task processing."
        bases: []
        methods:
          - run(queue_path: str, single: bool = False) -> int
          - _execute_task(task: TaskModel) -> StageResult

    functions:
      - startup_recovery(queue_path: str) -> int

types:
  TaskModel:
    kind: dataclass
    fields:
      - id: str
      - title: str
      - status: TaskStatus

dependencies:
  orchestrator.cli:
    - orchestrator.execution
    - orchestrator.observability
```
"""

from typing import Dict, List, Optional
from dataclasses import dataclass


@dataclass
class SkeletonSchema:
    """
    Schema definition for SKELETON.yaml.

    This is the canonical format that:
    - SkeletonGenerator produces
    - SkeletonParser consumes
    - Planning agents expect
    """

    # Top-level sections
    SECTIONS = ["modules", "types", "dependencies", "metadata"]

    # Module fields
    MODULE_FIELDS = ["path", "module_name", "docstring", "imports", "classes", "functions"]

    # Class fields
    CLASS_FIELDS = ["docstring", "bases", "methods", "attributes"]

    # Function/method signature format
    FUNCTION_FORMAT = "{name}({params}){return_type}"
    # Example: "run(queue_path: str, single: bool = False) -> int"

    # Type definition fields
    TYPE_FIELDS = ["kind", "fields", "docstring"]
    # kind: "dataclass" | "enum" | "protocol" | "typealias"

    @staticmethod
    def validate(skeleton_data: Dict) -> List[str]:
        """
        Validate skeleton data against schema.

        Args:
            skeleton_data: Parsed SKELETON.yaml content

        Returns:
            List of validation errors (empty if valid)
        """
        # TODO: Implement validation logic
        raise NotImplementedError("Schema validation pending")

    @staticmethod
    def get_template() -> Dict:
        """
        Get empty skeleton template.

        Returns:
            Dict with skeleton structure and placeholder values
        """
        return {
            "metadata": {
                "generated_at": None,
                "generator_version": "1.0.0",
                "files_scanned": 0,
                "classes_found": 0,
                "functions_found": 0,
            },
            "modules": {},
            "types": {},
            "dependencies": {},
        }

    @staticmethod
    def get_example() -> Dict:
        """
        Get example skeleton structure for reference.

        Returns:
            Dict with sample skeleton data (per ADR-012 spec)
        """
        return {
            "metadata": {
                "generated_at": "2026-01-15T14:30:00Z",
                "generator_version": "1.0.0",
                "files_scanned": 45,
                "classes_found": 23,
                "functions_found": 187,
            },
            "modules": {
                "orchestrator": {
                    "path": "orchestrator/",
                    "module_name": "orchestrator",
                    "docstring": "Main orchestration module.",
                    "imports": ["pathlib.Path", "dataclasses.dataclass"],
                    "classes": {
                        "ExecutionLoop": {
                            "docstring": "Main execution loop for task processing.",
                            "bases": [],
                            "methods": [
                                "run(queue_path: str, single: bool = False) -> int",
                                "_execute_task(task: TaskModel) -> StageResult",
                            ],
                            "attributes": [],
                        }
                    },
                    "functions": [
                        "startup_recovery(queue_path: str) -> int",
                    ],
                }
            },
            "types": {
                "TaskModel": {
                    "kind": "dataclass",
                    "fields": {
                        "id": "str",
                        "title": "str",
                        "status": "TaskStatus",
                    },
                    "docstring": "Represents a task in the queue.",
                }
            },
            "dependencies": {
                "orchestrator.cli": [
                    "orchestrator.execution",
                    "orchestrator.observability",
                ]
            },
        }
