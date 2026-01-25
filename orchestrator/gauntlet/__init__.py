"""Gauntlet Loop: Adversarial artifact refinement.

Implements ADR-002's bounded adversarial iteration pattern where
Writer (Opus) defends artifacts against Critic (Pro) stress-testing.

Flow: Draft (Flash) -> Critic/Writer Loop (3-5 turns) -> Approved/Escalated
"""

from orchestrator.gauntlet.runner import (
    GauntletRunner,
    GauntletResult,
    GauntletConfig,
    GauntletStatus,
    run_gauntlet,
)

__all__ = [
    "GauntletRunner",
    "GauntletResult",
    "GauntletConfig",
    "GauntletStatus",
    "run_gauntlet",
]
