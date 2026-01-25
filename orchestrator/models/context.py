"""Context Packet models for ADR-018: Agent Execution Context.

ADR Hierarchy (Context Injection):
- ADR-000: The Constitution - WHY rich context matters (philosophy)
- ADR-018: The Data Model - WHAT ContextPacket contains (this module defines it)
- ADR-021: The Resolution - HOW to populate packets (uses these structures)

This module defines the data structures for Context Packets - the execution
context that accompanies tasks through the orchestrator pipeline. These
dataclasses are the canonical implementation of ADR-018's schema.

Context Packets solve the "time-travel problem" in multi-task phases where
Task B depends on Task A's output, but at planning time Task A hasn't run yet.
The solution: Contract-Driven Development where the Context Resolver DEFINES
contracts and enforces them on BOTH producer and consumer tasks.

Two types of context:
- Discovered Context: Brownfield (existing code) - extracted patterns/imports
- Contract Context: Greenfield (new code) - invented contracts between tasks

References:
- ADR-000: Global Context, Atomic Action (The Constitution - philosophy)
- ADR-018: Context Packets for Agent Execution (Data Model - this implements it)
- ADR-021: Recursive Context Strategy (Resolution - populates these structures)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional


# === Verification ===

@dataclass
class VerificationSpec:
    """Verification strategy for any artifact type (code, docs, config, data).

    Supports multiple verification approaches depending on artifact type:
    - command: Run a shell command (pytest, vitest, make test, etc.)
    - script: Execute a custom verification script
    - schema: Validate against JSON/YAML schema
    - manual: Requires human review (blocks for approval)
    - llm: Use LLM-based verification (for docs, prose, etc.)

    Attributes:
        type: Verification approach to use.
        command: Full command to run verification.
        success_exit_code: Expected exit code for success (default 0).
        timeout_secs: Verification timeout in seconds (default 60).
        framework: Test framework for code artifacts (pytest, vitest, jest, etc.).
        file_pattern: Test file pattern (*.test.ts, test_*.py, *_test.go).
        location: Where tests live (tests/, __tests__/, same dir).
        schema_path: Path to JSON Schema for data validation.
        linter: Linter for format validation (markdownlint, eslint, yamllint).
        chain: Chained verification steps to run sequentially.
    """

    type: Literal["command", "script", "schema", "manual", "llm"]
    command: str
    success_exit_code: int = 0
    timeout_secs: int = 60

    # For code artifacts
    framework: Optional[str] = None  # pytest, vitest, jest, go test, cargo test
    file_pattern: Optional[str] = None  # *.test.ts, test_*.py, *_test.go
    location: Optional[str] = None  # tests/, __tests__/, same dir

    # For non-code artifacts
    schema_path: Optional[str] = None  # JSON Schema for data validation
    linter: Optional[str] = None  # markdownlint, eslint, yamllint

    # Chained verification steps
    chain: Optional[list[dict[str, Any]]] = None


# === Artifacts & Contracts ===

@dataclass
class ArtifactSpec:
    """Specification for an artifact produced or consumed by a task.

    Used in contracts to define what a task creates (produces) or needs (consumes).
    Ensures producer and consumer tasks agree on format, location, and permissions.

    Attributes:
        artifact: File path or resource identifier.
        format: JSON schema or format description dict.
        permissions: Unix file permissions (default '644' for readable).
        from_task: For consumes only - which task produces this artifact.
    """

    artifact: str  # File path or resource name
    format: dict[str, Any]  # JSON schema or format description
    permissions: str = "644"  # Unix chmod (e.g., "600", "644", "755")
    from_task: Optional[str] = None  # For consumes: which task produces this


@dataclass
class Contract:
    """Producer/consumer contract between tasks.

    Solves the time-travel problem: when planning multi-task phases, Task B
    may depend on Task A's output. But at planning time, Task A hasn't run yet.
    The Contract defines what Task A MUST produce and what Task B expects,
    enforced on BOTH sides.

    Example:
        T-001 (Producer) - contract.produces = ~/.hc_auth with token format
        T-002 (Consumer) - contract.consumes = ~/.hc_auth, from_task="T-001"

    Attributes:
        produces: What this task creates (for producer tasks).
        consumes: What this task needs (for consumer tasks).
    """

    produces: Optional[ArtifactSpec] = None
    consumes: Optional[ArtifactSpec] = None


# === Secrets ===

@dataclass
class SecretSpec:
    """Secret/credential specification for secure artifact handling.

    Classifies secrets by their origin and handling requirements:
    - internal: Generated by prior task, documented in contract
    - user_required: External API key/credentials, blocks for INBOX request
    - generated: Can be created now (e.g., UUID), generate and document

    Attributes:
        type: Secret classification determining handling approach.
        name: Secret name/identifier (e.g., "HC_AUTH_TOKEN").
        source: Where the secret lives (file path, env var source).
        format: Format description (e.g., 'JSON: {"token": "<value>"}').
        provided_by: Task ID that provides this secret (for internal type).
        permissions: Unix file permissions for secret files (default '600').
        env_var: Environment variable name if exposed as env var.
        inbox_request: Whether to request from user via INBOX (for user_required).
    """

    type: Literal["internal", "user_required", "generated"]
    source: str  # Where the secret lives (file path, env var, etc.)
    name: Optional[str] = None  # Secret name/identifier
    format: Optional[str] = None  # Format description
    provided_by: Optional[str] = None  # Task ID that provides this
    permissions: str = "600"  # Restrictive by default
    env_var: Optional[str] = None  # Environment variable name
    inbox_request: bool = False  # Request from user via INBOX


# === Context Packet ===

@dataclass
class ContextPacket:
    """Complete execution context for a task.

    The ContextPacket provides everything a TDD agent needs to execute a task
    autonomously. It combines:
    - pattern_refs: Symbol anchors to existing code patterns to follow
    - dependencies: Required inputs (imports, files, URLs, style guides)
    - constraints: MUST/MUST NOT rules that map to test assertions
    - contract: Producer/consumer specs for inter-task dependencies
    - secrets: Credential handling specifications
    - verification: How to verify the task output

    Symbol anchors use format: file_path#symbol_type:symbol_name
    Types: def, class, method (class.method), const

    Example constraint mapping to test:
        Constraint: "MUST return HTTPException(401) for invalid tokens"
        Test assertion: assert response.status_code == 401

    Attributes:
        pattern_refs: Symbol anchors like 'file#def:name' for code patterns.
        dependencies: Required inputs (imports, files, URLs).
        constraints: MUST/MUST NOT rules mapping to test assertions.
        contract: Producer/consumer contract for inter-task deps.
        secrets: Secret/credential specifications.
        verification: How to verify the artifact.
    """

    pattern_refs: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    contract: Optional[Contract] = None
    secrets: Optional[SecretSpec] = None
    verification: Optional[VerificationSpec] = None

    @classmethod
    def empty(cls) -> "ContextPacket":
        """Create an empty ContextPacket.

        Useful as a default when context is not yet resolved or
        for tasks that don't require explicit context.

        Returns:
            ContextPacket with empty/default values.
        """
        return cls()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContextPacket":
        """Create a ContextPacket from a dictionary.

        Parses the nested structure from queue.json task context field.
        Handles missing fields gracefully with defaults.

        Args:
            data: Dictionary with context packet fields.

        Returns:
            Populated ContextPacket instance.

        Example:
            >>> data = {
            ...     "pattern_refs": ["api.py#def:health"],
            ...     "constraints": ["MUST use Depends()"],
            ...     "contract": {"produces": {"artifact": "~/.hc_auth", "format": {}}}
            ... }
            >>> packet = ContextPacket.from_dict(data)
        """
        # Parse contract if present
        contract = None
        if contract_data := data.get("contract"):
            produces = None
            consumes = None

            if produces_data := contract_data.get("produces"):
                produces = ArtifactSpec(
                    artifact=produces_data.get("artifact", ""),
                    format=produces_data.get("format", {}),
                    permissions=produces_data.get("permissions", "644"),
                    from_task=produces_data.get("from_task"),
                )

            if consumes_data := contract_data.get("consumes"):
                consumes = ArtifactSpec(
                    artifact=consumes_data.get("artifact", ""),
                    format=consumes_data.get("format", {}),
                    permissions=consumes_data.get("permissions", "644"),
                    from_task=consumes_data.get("from_task"),
                )

            contract = Contract(produces=produces, consumes=consumes)

        # Parse secrets if present
        secrets = None
        if secrets_data := data.get("secrets"):
            secret_type = secrets_data.get("type", "internal")
            # Validate type is one of the allowed values
            if secret_type not in ("internal", "user_required", "generated"):
                secret_type = "internal"

            secrets = SecretSpec(
                type=secret_type,  # type: ignore[arg-type]
                source=secrets_data.get("source", ""),
                name=secrets_data.get("name"),
                format=secrets_data.get("format"),
                provided_by=secrets_data.get("provided_by"),
                permissions=secrets_data.get("permissions", "600"),
                env_var=secrets_data.get("env_var"),
                inbox_request=secrets_data.get("inbox_request", False),
            )

        # Parse verification if present
        verification = None
        if verif_data := data.get("verification"):
            verif_type = verif_data.get("type", "command")
            # Validate type is one of the allowed values
            if verif_type not in ("command", "script", "schema", "manual", "llm"):
                verif_type = "command"

            verification = VerificationSpec(
                type=verif_type,  # type: ignore[arg-type]
                command=verif_data.get("command", ""),
                success_exit_code=verif_data.get("success_exit_code", 0),
                timeout_secs=verif_data.get("timeout_secs", 60),
                framework=verif_data.get("framework"),
                file_pattern=verif_data.get("file_pattern"),
                location=verif_data.get("location"),
                schema_path=verif_data.get("schema_path"),
                linter=verif_data.get("linter"),
                chain=verif_data.get("chain"),
            )

        return cls(
            pattern_refs=data.get("pattern_refs", []),
            dependencies=data.get("dependencies", []),
            constraints=data.get("constraints", []),
            contract=contract,
            secrets=secrets,
            verification=verification,
        )


# === Contract Validation ===

@dataclass
class IntegrationContext:
    """Integration context for ensuring code is wired into execution path.

    Specifies how new code should be integrated into the system to prevent
    orphan features. Used by Atomizer to generate WIRE tasks that connect
    BUILD task outputs to entry points.

    Attributes:
        requires_wiring: Whether this task's output needs to be wired in.
        wire_target: Entry point file to add integration (cli.py, api.py, etc.)
        wire_pattern: Code pattern for integration (e.g., "cli.add_command(x)")
        export_requirements: Symbols that must be exported for integration.
        call_site_hints: Hints about where the code should be called from.
    """

    requires_wiring: bool = False
    wire_target: Optional[str] = None  # Entry point file
    wire_pattern: Optional[str] = None  # Example: "cli.add_command(x)"
    export_requirements: list[str] = field(default_factory=list)
    call_site_hints: list[str] = field(default_factory=list)


@dataclass
class ContractValidationResult:
    """Result of pre-flight contract validation.

    Before dispatching a task, validate that:
    1. Required artifacts from producer tasks exist
    2. Artifact formats match contract specs
    3. Permissions are correctly set

    Attributes:
        valid: True if all contract requirements are satisfied.
        missing_artifacts: List of artifact paths that don't exist.
        format_mismatches: List of format validation failures.
        permission_warnings: List of permission issues (non-blocking).
    """

    valid: bool
    missing_artifacts: list[str] = field(default_factory=list)
    format_mismatches: list[str] = field(default_factory=list)
    permission_warnings: list[str] = field(default_factory=list)

    @classmethod
    def success(cls) -> "ContractValidationResult":
        """Create a successful validation result.

        Returns:
            ContractValidationResult with valid=True and empty lists.
        """
        return cls(valid=True)

    @classmethod
    def failure(
        cls,
        missing: Optional[list[str]] = None,
        mismatches: Optional[list[str]] = None,
        warnings: Optional[list[str]] = None,
    ) -> "ContractValidationResult":
        """Create a failed validation result.

        Args:
            missing: List of missing artifact paths.
            mismatches: List of format mismatch descriptions.
            warnings: List of permission warning descriptions.

        Returns:
            ContractValidationResult with valid=False and populated lists.
        """
        return cls(
            valid=False,
            missing_artifacts=missing or [],
            format_mismatches=mismatches or [],
            permission_warnings=warnings or [],
        )
