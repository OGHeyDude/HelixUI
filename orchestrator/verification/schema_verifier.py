"""Schema Verifier - JSON Schema validation for verification specs.

Implements the 'schema' verification type per ADR-020.
Validates data against JSON Schema definitions.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    """Result of a verification operation."""
    success: bool
    message: str
    details: Optional[Dict[str, Any]] = None


class SchemaVerifier:
    """Validates data against JSON Schema definitions.

    Supports:
    - Inline schema definitions
    - Schema file references
    - Common schema types (JSON, YAML)

    Usage:
        verifier = SchemaVerifier()
        result = verifier.verify(
            spec={'schema_path': 'schemas/task.json', 'data_path': 'tasks/001.json'},
            context={'workdir': '/path/to/project'}
        )
    """

    def __init__(self, schema_cache: Optional[Dict[str, Any]] = None):
        """Initialize the schema verifier.

        Args:
            schema_cache: Optional pre-loaded schemas keyed by path
        """
        self._schema_cache = schema_cache or {}
        self._validator_available = self._check_jsonschema()

    def _check_jsonschema(self) -> bool:
        """Check if jsonschema library is available."""
        try:
            import jsonschema
            return True
        except ImportError:
            logger.warning("jsonschema library not installed. Schema validation unavailable.")
            return False

    def verify(
        self,
        spec: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None
    ) -> VerificationResult:
        """Verify data against a JSON schema.

        Args:
            spec: Verification specification containing:
                - schema: Inline schema definition (dict), OR
                - schema_path: Path to schema file (str)
                - data: Inline data to validate (dict), OR
                - data_path: Path to data file (str)
            context: Optional context with:
                - workdir: Working directory for resolving paths

        Returns:
            VerificationResult with success status and validation details
        """
        if not self._validator_available:
            return VerificationResult(
                success=False,
                message="Schema validation unavailable: jsonschema library not installed",
                details={"error_type": "TOOL_UNAVAILABLE", "install": "pip install jsonschema"}
            )

        try:
            workdir = Path(context.get('workdir', '.')) if context else Path('.')

            # Load schema
            schema = self._load_schema(spec, workdir)
            if schema is None:
                return VerificationResult(
                    success=False,
                    message="No schema provided in spec (need 'schema' or 'schema_path')",
                    details={"error_type": "MISSING_SCHEMA"}
                )

            # Load data
            data = self._load_data(spec, workdir)
            if data is None:
                return VerificationResult(
                    success=False,
                    message="No data provided in spec (need 'data' or 'data_path')",
                    details={"error_type": "MISSING_DATA"}
                )

            # Validate
            return self._validate(schema, data)

        except Exception as e:
            logger.error(f"Schema verification error: {e}")
            return VerificationResult(
                success=False,
                message=f"Schema verification failed: {str(e)}",
                details={"error_type": "EXECUTION_ERROR", "exception": str(e)}
            )

    def _load_schema(
        self,
        spec: Dict[str, Any],
        workdir: Path
    ) -> Optional[Dict[str, Any]]:
        """Load schema from spec (inline or file)."""
        if 'schema' in spec:
            return spec['schema']

        if 'schema_path' in spec:
            schema_path = workdir / spec['schema_path']
            return self._load_json_file(schema_path)

        return None

    def _load_data(
        self,
        spec: Dict[str, Any],
        workdir: Path
    ) -> Optional[Any]:
        """Load data from spec (inline or file)."""
        if 'data' in spec:
            return spec['data']

        if 'data_path' in spec:
            data_path = workdir / spec['data_path']
            return self._load_json_file(data_path)

        return None

    def _load_json_file(self, path: Path) -> Optional[Any]:
        """Load JSON or YAML file."""
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        suffix = path.suffix.lower()
        content = path.read_text()

        if suffix in ['.yaml', '.yml']:
            try:
                import yaml
                return yaml.safe_load(content)
            except ImportError:
                raise ImportError("PyYAML not installed for YAML schema support")
        else:
            return json.loads(content)

    def _validate(
        self,
        schema: Dict[str, Any],
        data: Any
    ) -> VerificationResult:
        """Validate data against schema using jsonschema."""
        import jsonschema
        from jsonschema import Draft7Validator, ValidationError

        validator = Draft7Validator(schema)
        errors = list(validator.iter_errors(data))

        if not errors:
            return VerificationResult(
                success=True,
                message="Schema validation passed",
                details={"validated_fields": len(schema.get('properties', {}))}
            )

        # Format error messages
        error_messages = []
        for error in errors[:5]:  # Limit to first 5 errors
            path = '.'.join(str(p) for p in error.absolute_path) or 'root'
            error_messages.append(f"  - {path}: {error.message}")

        if len(errors) > 5:
            error_messages.append(f"  ... and {len(errors) - 5} more errors")

        return VerificationResult(
            success=False,
            message=f"Schema validation failed with {len(errors)} error(s):\n" + '\n'.join(error_messages),
            details={
                "error_type": "VALIDATION_FAILED",
                "error_count": len(errors),
                "errors": [
                    {
                        "path": '.'.join(str(p) for p in e.absolute_path) or 'root',
                        "message": e.message
                    }
                    for e in errors[:10]
                ]
            }
        )


def verify_schema(
    spec: Dict[str, Any],
    context: Optional[Dict[str, Any]] = None
) -> VerificationResult:
    """Module-level function for schema verification.

    Args:
        spec: Verification specification
        context: Optional execution context

    Returns:
        VerificationResult
    """
    verifier = SchemaVerifier()
    return verifier.verify(spec, context)
