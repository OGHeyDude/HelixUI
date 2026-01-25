"""Regression Detector for ping-pong loop prevention.

Detects when the system is oscillating between two or more error states,
preventing infinite retry loops by identifying repeated error signatures.

Reference: ADR-015-self-healing-pipeline.md
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from orchestrator.context import IterationContext


@dataclass
class RegressionResult:
    """Result of regression detection check."""

    is_regression: bool
    original_attempt: int | None = None
    current_attempt: int | None = None
    recommendation: str | None = None


class RegressionDetector:
    """Detect ping-pong loops between errors.

    Tracks error signatures across attempts and identifies when the
    same error pattern reappears, indicating oscillation between states.
    """

    def check(self, ctx: "IterationContext", new_error: str) -> RegressionResult:
        """Check if new error matches a previous one.

        Args:
            ctx: Current iteration context with error history
            new_error: The new error message to check

        Returns:
            RegressionResult indicating if this is a regression
        """
        new_sig = self._extract_error_signature(new_error)

        # Check if this signature exists in history
        if new_sig in ctx.error_signatures:
            # Find when we first saw this error
            for err in ctx.tdd_errors:
                if hasattr(err, "signature") and err.signature == new_sig:
                    return RegressionResult(
                        is_regression=True,
                        original_attempt=err.attempt,
                        current_attempt=ctx.attempt_number,
                        recommendation="BLOCK - ping-pong loop detected",
                    )

        return RegressionResult(is_regression=False)

    def _extract_error_signature(self, error: str) -> str:
        """Extract a normalized signature from an error message.

        Normalizes the error by:
        - Converting to lowercase
        - Removing line numbers and file paths
        - Truncating to consistent length

        Args:
            error: Raw error message

        Returns:
            Normalized error signature for comparison
        """
        import re

        normalized = error.lower()

        # Remove line numbers (e.g., "line 42", ":42:")
        normalized = re.sub(r"line \d+", "line N", normalized)
        normalized = re.sub(r":\d+:", ":N:", normalized)

        # Remove common path prefixes
        normalized = re.sub(r"/[a-z/_-]+/", "/PATH/", normalized)

        # Remove timestamps if present
        normalized = re.sub(
            r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}",
            "TIMESTAMP",
            normalized,
        )

        # Remove hex addresses
        normalized = re.sub(r"0x[a-f0-9]+", "0xADDR", normalized)

        # Take first 100 chars as signature
        return normalized[:100]

    def detect_oscillation(
        self, ctx: "IterationContext", window_size: int = 4
    ) -> bool:
        """Detect oscillation patterns in recent errors.

        Checks if the same error patterns are repeating within a window
        of recent attempts, suggesting the system is stuck in a loop.

        Args:
            ctx: Current iteration context
            window_size: Number of recent attempts to check

        Returns:
            True if oscillation detected
        """
        if len(ctx.tdd_errors) < window_size:
            return False

        # Get signatures from recent errors
        recent = ctx.tdd_errors[-window_size:]
        signatures = [
            getattr(err, "signature", self._extract_error_signature(err.error))
            for err in recent
        ]

        # Check for repeated signatures in window
        seen = set()
        for sig in signatures:
            if sig in seen:
                return True
            seen.add(sig)

        return False
