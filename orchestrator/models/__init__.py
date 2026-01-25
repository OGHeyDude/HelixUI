"""H-Conductor models package.

Provides data models for the orchestrator system:
- queue: Task queue models (TaskModel, QueueModel, TaskStatus)
- context: Context Packet models (ADR-018) for agent execution
- task: ExecutionRecord for BMad-inspired execution audit trail
- verification: Claim dataclasses for verification stage (ADR-017)
"""

# Queue models (existing - moved from orchestrator/models.py)
from orchestrator.models.queue import (
    TaskModel,
    QueueModel,
    TaskStatus,
    TaskType,
    TDDStrategy,  # ADR-010: TDD strategy variants
)

# Execution audit trail (BMad Feature 2)
from orchestrator.models.task import ExecutionRecord

# Context Packet models (ADR-018)
from orchestrator.models.context import (
    ArtifactSpec,
    Contract,
    ContractValidationResult,
    ContextPacket,
    SecretSpec,
    VerificationSpec,
)

# Verification models (ADR-017)
from orchestrator.models.verification import (
    ClaimType,
    ClaimStatus,
    VerifiableClaim,
    WitnessArtifact,
    ClaimResult,
    VerifyResult,
    ClaimSet,
)

__all__ = [
    # Queue models
    "TaskModel",
    "QueueModel",
    "TaskStatus",
    "TaskType",
    "TDDStrategy",  # ADR-010
    # Execution audit trail (BMad Feature 2)
    "ExecutionRecord",
    # Context Packet models
    "ArtifactSpec",
    "Contract",
    "ContractValidationResult",
    "ContextPacket",
    "SecretSpec",
    "VerificationSpec",
    # Verification models
    "ClaimType",
    "ClaimStatus",
    "VerifiableClaim",
    "WitnessArtifact",
    "ClaimResult",
    "VerifyResult",
    "ClaimSet",
]