---
version: V1.0.0
timestamp: 2026-01-18
tags: [verification, testing, qa]
description: "Core logic for the verification stage of the H-Claude orchestrator."
---

# Verification Stage

This folder contains components for verifying task execution results against claims and specifications.

## Components

- `verifier.py`: Core verification functions (syntax check, artifact verification).
- `verifier_agent.py`: `VerifierAgent` which uses HC-Pro to verify claims with SOURCE-IMMUTABLE privileges.
- `checklist.py`: `ChecklistGenerator` for creating markdown verification checklists.
- `metrics.py`: `RealityTracker` for measuring verification accuracy and drift.
- `service_manager.py`: Management of external services used during verification.

## Workflow

1. **Checklist Generation**: `ChecklistGenerator` creates a list of verifiable claims from task output.
2. **Verification Execution**: `VerifierAgent` (or `verifier.py` functions) executes checks (tests, file presence, etc.).
3. **Metric Tracking**: `RealityTracker` records results to detect "hallucinations" or verification failures.
