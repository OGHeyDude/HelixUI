from .service_manager import ServiceManager, ManagedService
from .verifier import (
    VerificationResult,
    verify_artifact,
    verify_syntax,
    verify_task_artifacts,
    run_verification_command,
    route_verification,
    VERIFICATION_TYPE_COMMAND,
    VERIFICATION_TYPE_SCRIPT,
    VERIFICATION_TYPE_SCHEMA,
    VERIFICATION_TYPE_LINT,
    VERIFICATION_TYPE_MANUAL,
    VERIFICATION_TYPE_LLM,
    VALID_VERIFICATION_TYPES,
)
from .checklist import ChecklistGenerator
from .metrics import RealityTracker, RealityMetricResult
from .verifier_agent import VerifierAgent
from .stage import VerifyStage, stage_verify
from .rejection import VerificationRejection

# New verification modules (ADR-017)
from .ground_truth import (
    GroundTruthVerifier,
    verify_file_exists,
    verify_lines_changed,
    verify_test_passes,
    verify_function_exists,
    verify_endpoint_returns,
)
from .integration import IntegrationVerifier, IntegrationResult

# ADR-020 Verification Protocols
from .schema_verifier import SchemaVerifier, verify_schema
from .lint_verifier import LintVerifier, verify_lint
from .manual_verifier import ManualVerifier, verify_manual
from .llm_verifier import LLMVerifier, verify_llm

__all__ = [
    "ServiceManager",
    "ManagedService",
    "VerificationResult",
    "verify_artifact",
    "verify_syntax",
    "verify_task_artifacts",
    "run_verification_command",
    "route_verification",
    "VERIFICATION_TYPE_COMMAND",
    "VERIFICATION_TYPE_SCRIPT",
    "VERIFICATION_TYPE_SCHEMA",
    "VERIFICATION_TYPE_LINT",
    "VERIFICATION_TYPE_MANUAL",
    "VERIFICATION_TYPE_LLM",
    "VALID_VERIFICATION_TYPES",
    "ChecklistGenerator",
    "RealityTracker",
    "RealityMetricResult",
    "VerifierAgent",
    "VerifyStage",
    "stage_verify",
    "VerificationRejection",
    # Ground Truth
    "GroundTruthVerifier",
    "verify_file_exists",
    "verify_lines_changed",
    "verify_test_passes",
    "verify_function_exists",
    "verify_endpoint_returns",
    # Integration
    "IntegrationVerifier",
    "IntegrationResult",
    # ADR-020 Verification Protocols
    "SchemaVerifier",
    "verify_schema",
    "LintVerifier",
    "verify_lint",
    "ManualVerifier",
    "verify_manual",
    "LLMVerifier",
    "verify_llm",
]