"""Applicator - Apply learned configurations.

Implements multi-layer governance for applying learning recommendations:
- Layer 1: Auto-apply within bounds (immediate, safeguarded)
- Layer 2: Apply with probationary status (retroactive veto within window)
- Layer 3: Draft ADR for manual approval
"""

import uuid
import json
import logging
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from orchestrator.learning.learning_yaml import LearningConfig
from orchestrator.hd.inbox_writer import InboxWriter

logger = logging.getLogger(__name__)

@dataclass
class ApplyResult:
    """Result of applying a recommendation."""
    application_id: str
    status: str  # 'applied', 'failed', 'rolled_back', 'staged', 'experimental', 'draft'
    strategy: str
    recommendation: Dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    details: Optional[str] = None
    adr_path: Optional[str] = None  # Path to ADR draft for Layer 3


@dataclass
class Layer3Recommendation:
    """Recommendation requiring manual HD approval (Layer 3).

    Per ADR-023: Layer 3 changes affect prompts, workflow, or other
    high-impact areas that require explicit human review via ADR process.
    """
    id: str
    pattern_id: Optional[str] = None
    category: str = "investigation"  # investigation, workflow, prompt
    action: str = "investigate"
    target: str = ""
    rationale: str = ""
    suggested_steps: List[str] = field(default_factory=list)
    context: Optional[str] = None
    error_signature: Optional[str] = None

@dataclass
class ValidationResult:
    """Result of validating a change."""
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class ProbationaryChange:
    """Tracks a Layer 2 change in probationary status.

    Per ADR-023: Layer 2 changes are applied immediately (no blocking)
    but monitored for a veto window. If HD vetos or performance degrades
    below threshold (0.8), the change is rolled back. After the window
    expires without issues, status upgrades to stable.
    """
    change_id: str
    recommendation: Dict[str, Any]
    old_value: Any
    applied_at: str = field(default_factory=lambda: datetime.now().isoformat())
    expires_at: str = ""  # Set based on VETO_WINDOW
    status: str = "probationary"  # probationary, stable, rolled_back, vetoed
    rollback_threshold: float = 0.8  # Stricter than Layer 1's 0.7
    vetoed_by_hd: bool = False
    veto_reason: Optional[str] = None
    success_rate: float = 1.0  # Updated periodically
    tasks_since_applied: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "change_id": self.change_id,
            "recommendation": self.recommendation,
            "old_value": self.old_value,
            "applied_at": self.applied_at,
            "expires_at": self.expires_at,
            "status": self.status,
            "rollback_threshold": self.rollback_threshold,
            "vetoed_by_hd": self.vetoed_by_hd,
            "veto_reason": self.veto_reason,
            "success_rate": self.success_rate,
            "tasks_since_applied": self.tasks_since_applied,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProbationaryChange":
        """Create from dictionary."""
        return cls(
            change_id=data["change_id"],
            recommendation=data["recommendation"],
            old_value=data["old_value"],
            applied_at=data.get("applied_at", datetime.now().isoformat()),
            expires_at=data.get("expires_at", ""),
            status=data.get("status", "probationary"),
            rollback_threshold=data.get("rollback_threshold", 0.8),
            vetoed_by_hd=data.get("vetoed_by_hd", False),
            veto_reason=data.get("veto_reason"),
            success_rate=data.get("success_rate", 1.0),
            tasks_since_applied=data.get("tasks_since_applied", 0),
        )


class Applicator:
    """Multi-layer applicator for learned rules.

    Implements governance layers per ADR-023:
    - Layer 1: Auto-apply thresholds within bounds (immediate)
    - Layer 2: Apply with probationary status (retroactive veto within 2hr)
    - Layer 3: Draft ADR for manual HD approval
    """

    # Layer 2 constants per ADR-023
    VETO_WINDOW = timedelta(hours=2)
    PROBATIONARY_ROLLBACK_THRESHOLD = 0.8  # Stricter than Layer 1's 0.7

    def __init__(
        self,
        learning_config_path: str = ".claude/learning.yaml",
        history_path: str = ".claude/learning_history.json",
        probationary_path: str = ".claude/probationary_changes.json",
        inbox_path: str = ".claude/PM/INBOX.md",
    ):
        self.learning_config = LearningConfig(learning_config_path)
        self.history_path = Path(history_path)
        self.probationary_path = Path(probationary_path)
        self.inbox_path = inbox_path
        self.history: List[Dict[str, Any]] = []
        self.probationary_changes: List[ProbationaryChange] = []
        self._load_history()
        self._load_probationary()

    def _load_history(self) -> None:
        """Load application history from disk."""
        if self.history_path.exists():
            try:
                with self.history_path.open('r') as f:
                    self.history = json.load(f)
            except (json.JSONDecodeError, IOError):
                self.history = []
        else:
            self.history = []

    def _save_history(self) -> None:
        """Save application history to disk."""
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        with self.history_path.open('w') as f:
            json.dump(self.history, f, indent=2)

    def _load_probationary(self) -> None:
        """Load probationary changes from disk."""
        if self.probationary_path.exists():
            try:
                with self.probationary_path.open('r') as f:
                    data = json.load(f)
                    self.probationary_changes = [
                        ProbationaryChange.from_dict(d) for d in data
                    ]
            except (json.JSONDecodeError, IOError):
                self.probationary_changes = []
        else:
            self.probationary_changes = []

    def _save_probationary(self) -> None:
        """Save probationary changes to disk."""
        self.probationary_path.parent.mkdir(parents=True, exist_ok=True)
        with self.probationary_path.open('w') as f:
            json.dump([pc.to_dict() for pc in self.probationary_changes], f, indent=2)

    def validate_change(self, change: Dict[str, Any]) -> ValidationResult:
        """Validate a recommendation before application."""
        errors = []
        if not isinstance(change, dict):
            errors.append("Recommendation must be a dictionary")
            return ValidationResult(is_valid=False, errors=errors)
        
        required_fields = {"type", "key", "value"}
        for field_name in required_fields:
            if field_name not in change:
                errors.append(f"Recommendation must have a '{field_name}'")
            
        valid_types = {"threshold", "pattern", "rule"}
        if "type" in change and change["type"] not in valid_types:
            errors.append(f"Invalid type: {change['type']}. Must be one of {valid_types}")

        return ValidationResult(is_valid=len(errors) == 0, errors=errors)

    def apply_recommendation(self, recommendation: Dict[str, Any], strategy: str) -> ApplyResult:
        """Apply a learning recommendation using the specified strategy."""
        validation = self.validate_change(recommendation)
        if not validation.is_valid:
            return ApplyResult(
                application_id=str(uuid.uuid4()),
                status="failed",
                strategy=strategy,
                recommendation=recommendation,
                details=f"Validation failed: {', '.join(validation.errors)}"
            )

        app_id = str(uuid.uuid4())
        
        if strategy == "immediate":
            return self._apply_immediate(app_id, recommendation)
        elif strategy == "staged":
            return self._apply_staged(app_id, recommendation)
        elif strategy == "experimental":
            return self._apply_experimental(app_id, recommendation)
        elif strategy == "probationary":
            return self._apply_layer_2(app_id, recommendation)
        else:
            return ApplyResult(
                application_id=app_id,
                status="failed",
                strategy=strategy,
                recommendation=recommendation,
                details=f"Unknown strategy: {strategy}"
            )

    def _apply_immediate(self, app_id: str, recommendation: Dict[str, Any]) -> ApplyResult:
        """Apply recommendation immediately to the active config."""
        self.learning_config.load()
        
        rtype = recommendation["type"]
        key = recommendation["key"]
        val = recommendation["value"]
        
        # Save old value for rollback
        old_value = None
        if rtype == "threshold":
            old_value = self.learning_config.get_threshold(key)
            self.learning_config.set_threshold(key, val)
        elif rtype == "pattern":
            old_value = self.learning_config.get_pattern(key)
            self.learning_config.set_pattern(key, val)
        elif rtype == "rule":
            old_value = self.learning_config.get_rule(key)
            self.learning_config.set_rule(key, val)
            
        self.learning_config.save()
        
        result = ApplyResult(
            application_id=app_id,
            status="applied",
            strategy="immediate",
            recommendation=recommendation
        )
        
        self.history.append({
            "application_id": app_id,
            "status": "applied",
            "strategy": "immediate",
            "recommendation": recommendation,
            "old_value": old_value,
            "timestamp": result.timestamp
        })
        self._save_history()
        return result

    def _apply_staged(self, app_id: str, recommendation: Dict[str, Any]) -> ApplyResult:
        """Stage a recommendation for future application."""
        result = ApplyResult(
            application_id=app_id,
            status="staged",
            strategy="staged",
            recommendation=recommendation,
            details="Recommendation staged for future application"
        )
        self.history.append({
            "application_id": app_id,
            "status": "staged",
            "strategy": "staged",
            "recommendation": recommendation,
            "timestamp": result.timestamp
        })
        self._save_history()
        return result

    def _apply_experimental(self, app_id: str, recommendation: Dict[str, Any]) -> ApplyResult:
        """Apply a recommendation in experimental mode."""
        result = ApplyResult(
            application_id=app_id,
            status="experimental",
            strategy="experimental",
            recommendation=recommendation,
            details="Recommendation applied in experimental mode"
        )
        self.history.append({
            "application_id": app_id,
            "status": "experimental",
            "strategy": "experimental",
            "recommendation": recommendation,
            "timestamp": result.timestamp
        })
        self._save_history()
        return result

    def _apply_layer_2(self, app_id: str, recommendation: Dict[str, Any]) -> ApplyResult:
        """Apply recommendation with probationary status (Layer 2).

        Per ADR-023:
        - Changes applied immediately (no blocking)
        - HD notified via INBOX
        - Probationary status for 2 hours (stricter rollback threshold 0.8 vs 0.7)
        - HD can retroactively veto within window -> triggers rollback
        - If no veto, status upgrades to "stable"
        """
        self.learning_config.load()

        rtype = recommendation["type"]
        key = recommendation["key"]
        val = recommendation["value"]

        # Save old value for potential rollback
        old_value = None
        if rtype == "threshold":
            old_value = self.learning_config.get_threshold(key)
            self.learning_config.set_threshold(key, val)
        elif rtype == "pattern":
            old_value = self.learning_config.get_pattern(key)
            self.learning_config.set_pattern(key, val)
        elif rtype == "rule":
            old_value = self.learning_config.get_rule(key)
            self.learning_config.set_rule(key, val)

        self.learning_config.save()

        now = datetime.now()
        expires_at = now + self.VETO_WINDOW

        # Create probationary change record
        probationary_change = ProbationaryChange(
            change_id=app_id,
            recommendation=recommendation,
            old_value=old_value,
            applied_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            status="probationary",
            rollback_threshold=self.PROBATIONARY_ROLLBACK_THRESHOLD,
        )
        self.probationary_changes.append(probationary_change)
        self._save_probationary()

        # Record in history
        result = ApplyResult(
            application_id=app_id,
            status="probationary",
            strategy="probationary",
            recommendation=recommendation,
            details=f"Applied with probationary status. Veto window ends: {expires_at.isoformat()}"
        )

        self.history.append({
            "application_id": app_id,
            "status": "probationary",
            "strategy": "probationary",
            "recommendation": recommendation,
            "old_value": old_value,
            "timestamp": result.timestamp,
            "expires_at": expires_at.isoformat(),
        })
        self._save_history()

        # Notify HD via INBOX
        self._notify_probationary_change(probationary_change)

        logger.info(f"Layer 2 change applied: {key} = {val} (probationary until {expires_at.isoformat()})")
        return result

    def _notify_probationary_change(self, change: ProbationaryChange) -> None:
        """Notify HD about a probationary change via INBOX."""
        try:
            inbox = InboxWriter(self.inbox_path)
            rec = change.recommendation
            message = (
                f"**Learning Loop:** Applied `{rec['key']}` = `{rec['value']}` "
                f"(was: `{change.old_value}`)\n\n"
                f"This change is **probationary** until `{change.expires_at}`.\n"
                f"Use `hc learn --veto {change.change_id}` to rollback."
            )
            inbox.log("INFO", message, action=f"Veto with: hc learn --veto {change.change_id}")
        except Exception as e:
            logger.warning(f"Failed to notify HD about probationary change: {e}")

    def rollback(self, application_id: str, reason: str = "manual") -> bool:
        """Rollback a specific application.

        Args:
            application_id: The ID of the application to rollback.
            reason: Why the rollback is happening (manual, hd_veto, performance_degraded).

        Returns:
            True if rollback succeeded, False if application not found.
        """
        entry = next((e for e in self.history if e["application_id"] == application_id), None)
        if not entry:
            return False

        if entry["status"] == "rolled_back":
            return True

        # Check if this is a status that doesn't affect the config
        non_config_statuses = {"staged", "experimental"}
        if entry["status"] in non_config_statuses:
            entry["status"] = "rolled_back"
            entry["rollback_reason"] = reason
            self._save_history()
            return True

        # For applied or probationary, we need to revert the config
        recommendation = entry["recommendation"]
        old_value = entry.get("old_value")

        self.learning_config.load()
        rtype = recommendation["type"]
        key = recommendation["key"]

        if rtype == "threshold":
            self.learning_config.set_threshold(key, old_value)
        elif rtype == "pattern":
            self.learning_config.set_pattern(key, old_value)
        elif rtype == "rule":
            self.learning_config.set_rule(key, old_value)

        self.learning_config.save()

        entry["status"] = "rolled_back"
        entry["rollback_reason"] = reason
        self._save_history()

        # Also update probationary record if exists (but preserve vetoed status)
        prob_change = next(
            (pc for pc in self.probationary_changes if pc.change_id == application_id),
            None
        )
        if prob_change and prob_change.status not in ("vetoed", "rolled_back"):
            prob_change.status = "rolled_back"
            self._save_probationary()

        logger.info(f"Rolled back {application_id}: {key} reverted to {old_value} (reason: {reason})")
        return True

    def get_application_history(self) -> List[Dict[str, Any]]:
        """Return the history of all applications."""
        return self.history

    # =========================================================================
    # Layer 2: Probationary Change Management
    # =========================================================================

    def get_active_probationary_changes(self) -> List[ProbationaryChange]:
        """Return all active (non-expired, non-rolled-back) probationary changes."""
        return [pc for pc in self.probationary_changes if pc.status == "probationary"]

    def get_probationary_change(self, change_id: str) -> Optional[ProbationaryChange]:
        """Get a specific probationary change by ID."""
        return next(
            (pc for pc in self.probationary_changes if pc.change_id == change_id),
            None
        )

    def check_probationary_status(self) -> List[Dict[str, Any]]:
        """Check all probationary changes and handle expirations/degradations.

        Called periodically by the daemon or at session start.

        Returns:
            List of actions taken (promotions, rollbacks).
        """
        actions: List[Dict[str, Any]] = []
        now = datetime.now()

        for change in self.probationary_changes:
            if change.status != "probationary":
                continue

            # Check for HD veto
            if change.vetoed_by_hd:
                self.rollback(change.change_id, reason="hd_veto")
                actions.append({
                    "action": "rollback",
                    "change_id": change.change_id,
                    "reason": "hd_veto",
                    "veto_reason": change.veto_reason,
                })
                self._notify_rollback(change, "hd_veto")
                continue

            # Check for performance degradation
            if change.success_rate < change.rollback_threshold:
                self.rollback(change.change_id, reason="performance_degraded")
                actions.append({
                    "action": "rollback",
                    "change_id": change.change_id,
                    "reason": "performance_degraded",
                    "success_rate": change.success_rate,
                    "threshold": change.rollback_threshold,
                })
                self._notify_rollback(change, "performance_degraded")
                continue

            # Check if veto window has expired -> promote to stable
            expires_at = datetime.fromisoformat(change.expires_at)
            if now > expires_at:
                change.status = "stable"
                self._save_probationary()
                # Update history entry as well
                entry = next(
                    (e for e in self.history if e["application_id"] == change.change_id),
                    None
                )
                if entry:
                    entry["status"] = "stable"
                    self._save_history()
                actions.append({
                    "action": "promote",
                    "change_id": change.change_id,
                    "new_status": "stable",
                })
                self._notify_promotion(change)

        return actions

    def veto_change(self, change_id: str, reason: Optional[str] = None) -> bool:
        """Veto a probationary change (HD action).

        Args:
            change_id: The ID of the probationary change to veto.
            reason: Optional reason for the veto.

        Returns:
            True if veto was applied, False if change not found or not vetoable.
        """
        change = self.get_probationary_change(change_id)
        if not change:
            logger.warning(f"Veto failed: change {change_id} not found")
            return False

        if change.status != "probationary":
            logger.warning(f"Veto failed: change {change_id} status is {change.status}, not probationary")
            return False

        # Check if still within veto window
        now = datetime.now()
        expires_at = datetime.fromisoformat(change.expires_at)
        if now > expires_at:
            logger.warning(f"Veto failed: veto window expired at {change.expires_at}")
            return False

        # Mark as vetoed and rollback
        change.vetoed_by_hd = True
        change.veto_reason = reason
        change.status = "vetoed"
        self._save_probationary()

        # Perform the rollback
        self.rollback(change_id, reason="hd_veto")

        logger.info(f"Change {change_id} vetoed by HD: {reason}")
        return True

    def approve_change(self, change_id: str) -> bool:
        """Approve a probationary change early (promotes to stable).

        Args:
            change_id: The ID of the probationary change to approve.

        Returns:
            True if approval succeeded, False if change not found.
        """
        change = self.get_probationary_change(change_id)
        if not change:
            logger.warning(f"Approve failed: change {change_id} not found")
            return False

        if change.status != "probationary":
            logger.warning(f"Approve failed: change {change_id} status is {change.status}")
            return False

        change.status = "stable"
        self._save_probationary()

        # Update history entry
        entry = next(
            (e for e in self.history if e["application_id"] == change_id),
            None
        )
        if entry:
            entry["status"] = "stable"
            self._save_history()

        logger.info(f"Change {change_id} approved early, promoted to stable")
        return True

    def update_probationary_metrics(
        self,
        change_id: str,
        success_rate: float,
        tasks_count: int,
    ) -> None:
        """Update metrics for a probationary change.

        Called by the execution pipeline to track performance under the new config.

        Args:
            change_id: The probationary change ID.
            success_rate: Current success rate since the change was applied.
            tasks_count: Number of tasks run since the change.
        """
        change = self.get_probationary_change(change_id)
        if change and change.status == "probationary":
            change.success_rate = success_rate
            change.tasks_since_applied = tasks_count
            self._save_probationary()

    def _notify_rollback(self, change: ProbationaryChange, reason: str) -> None:
        """Notify HD about a rollback via INBOX."""
        try:
            inbox = InboxWriter(self.inbox_path)
            rec = change.recommendation

            if reason == "hd_veto":
                message = (
                    f"**Learning Loop Rollback:** `{rec['key']}` reverted to `{change.old_value}`\n\n"
                    f"Reason: HD veto"
                )
                if change.veto_reason:
                    message += f" - {change.veto_reason}"
            else:
                message = (
                    f"**Learning Loop Rollback:** `{rec['key']}` reverted to `{change.old_value}`\n\n"
                    f"Reason: Performance degraded below threshold "
                    f"({change.success_rate:.2f} < {change.rollback_threshold})"
                )

            inbox.log("INFO", message)
        except Exception as e:
            logger.warning(f"Failed to notify rollback: {e}")

    def _notify_promotion(self, change: ProbationaryChange) -> None:
        """Notify HD about a change being promoted to stable."""
        try:
            inbox = InboxWriter(self.inbox_path)
            rec = change.recommendation
            message = (
                f"**Learning Loop:** `{rec['key']}` = `{rec['value']}` "
                f"promoted to **stable**\n\n"
                f"Veto window expired with no issues. Change is now permanent."
            )
            inbox.log("INFO", message)
        except Exception as e:
            logger.warning(f"Failed to notify promotion: {e}")

    # =========================================================================
    # Layer 3: ADR Draft Generation (Manual Approval Required)
    # =========================================================================

    def draft_layer_3(
        self,
        recommendation: Dict[str, Any],
        adr_base_path: str = ".claude/PM/SSoT/ADRs",
        journal_path: str = ".claude/learning_journal.yaml"
    ) -> ApplyResult:
        """Generate ADR draft for Layer 3 (manual approval) recommendations.

        Per ADR-023 Layer 3 spec:
        - Manual approval required (HD explicit)
        - Scope: Prompts, workflow changes
        - Output: ADR draft file at .claude/PM/SSoT/ADRs/DRAFT-{rec_id}.md

        Args:
            recommendation: Dict containing at minimum:
                - id: Recommendation ID (e.g., "REC-003")
                - rationale: Why this change is recommended
                - target: What is being changed
                - Optional: pattern_id, category, action, suggested_steps, context
            adr_base_path: Directory for ADR files
            journal_path: Path to learning journal

        Returns:
            ApplyResult with status='draft' and adr_path set
        """
        app_id = str(uuid.uuid4())
        rec_id = recommendation.get("id", f"REC-{app_id[:8].upper()}")

        # Validate recommendation has required fields for Layer 3
        if "rationale" not in recommendation:
            return ApplyResult(
                application_id=app_id,
                status="failed",
                strategy="layer_3",
                recommendation=recommendation,
                details="Layer 3 recommendation must have 'rationale'"
            )

        try:
            # Generate ADR content
            adr_content = self._generate_adr_draft(recommendation, rec_id)

            # Write ADR draft file
            adr_dir = Path(adr_base_path)
            adr_dir.mkdir(parents=True, exist_ok=True)
            adr_path = adr_dir / f"DRAFT-{rec_id}.md"
            adr_path.write_text(adr_content)

            # Notify via INBOX
            self._notify_layer_3_draft(rec_id, recommendation, str(adr_path))

            # Log to journal
            self._log_draft_to_journal(journal_path, rec_id, recommendation, str(adr_path))

            result = ApplyResult(
                application_id=app_id,
                status="draft",
                strategy="layer_3",
                recommendation=recommendation,
                details=f"ADR draft created at {adr_path}",
                adr_path=str(adr_path)
            )

            # Record in history
            self.history.append({
                "application_id": app_id,
                "status": "draft",
                "strategy": "layer_3",
                "recommendation": recommendation,
                "adr_path": str(adr_path),
                "timestamp": result.timestamp
            })
            self._save_history()

            logger.info(f"Layer 3 ADR draft created: {adr_path}")
            return result

        except Exception as e:
            logger.error(f"Failed to create Layer 3 ADR draft: {e}")
            return ApplyResult(
                application_id=app_id,
                status="failed",
                strategy="layer_3",
                recommendation=recommendation,
                details=f"Failed to create ADR draft: {str(e)}"
            )

    def _generate_adr_draft(self, recommendation: Dict[str, Any], rec_id: str) -> str:
        """Generate ADR markdown content from recommendation.

        Follows the standard ADR format used in this project:
        - Status: DRAFT (pending HD approval)
        - Context: From recommendation rationale and patterns
        - Decision: Proposed change
        - Consequences: Expected impact
        """
        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")

        # Extract fields with defaults
        target = recommendation.get("target", "Unknown Target")
        rationale = recommendation.get("rationale", "No rationale provided")
        category = recommendation.get("category", "investigation")
        action = recommendation.get("action", "investigate")
        pattern_id = recommendation.get("pattern_id", "N/A")
        context = recommendation.get("context", "")
        error_signature = recommendation.get("error_signature", "")
        suggested_steps = recommendation.get("suggested_steps", [])

        # Build suggested steps markdown
        if suggested_steps:
            steps_md = "\n".join(f"- {step}" for step in suggested_steps)
        else:
            steps_md = "- Review the recommendation\n- Determine appropriate action\n- Update or reject this ADR"

        # Build context section
        context_section = rationale
        if context:
            context_section += f"\n\n**Additional Context:**\n{context}"
        if error_signature:
            context_section += f"\n\n**Error Signature:** `{error_signature}`"

        adr_content = f"""# DRAFT-{rec_id}: {self._title_from_target(target)}

**Status:** DRAFT
**Date:** {date_str}
**Deciders:** HD (pending)
**Source:** Learning Loop - Retrospective Agent
**Pattern ID:** {pattern_id}
**Category:** {category}

---

## Context

{context_section}

---

## Decision

**Action:** {action}
**Target:** {target}

### Proposed Changes

{steps_md}

---

## Consequences

### Positive

- Addresses the identified pattern/issue
- Reduces future occurrences of this error type
- Improves system reliability

### Negative

- Requires manual review and approval
- May need additional investigation
- Could have unforeseen side effects

### Risks

- The proposed change may not fully address the root cause
- Implementation complexity unknown until further analysis

---

## Approval Workflow

1. HD reviews this draft
2. If approved: Rename to `ADR-XXX-{self._slug_from_target(target)}.md` with ACCEPTED status
3. If rejected: Delete this file or update status to REJECTED with reason
4. Update NORTHSTAR if needed

---

## References

- Learning Loop: ADR-023
- Generated: {now.isoformat()}
- Recommendation ID: {rec_id}
"""
        return adr_content

    def _title_from_target(self, target: str) -> str:
        """Generate a readable title from target identifier."""
        # Convert snake_case or kebab-case to Title Case
        words = target.replace("_", " ").replace("-", " ").split()
        return " ".join(word.capitalize() for word in words)

    def _slug_from_target(self, target: str) -> str:
        """Generate a slug for file naming from target."""
        # Convert to lowercase kebab-case
        slug = target.lower().replace("_", "-").replace(" ", "-")
        # Remove any characters that aren't alphanumeric or hyphens
        return "".join(c for c in slug if c.isalnum() or c == "-")

    def _notify_layer_3_draft(
        self,
        rec_id: str,
        recommendation: Dict[str, Any],
        adr_path: str
    ) -> None:
        """Write notification to INBOX about Layer 3 ADR draft."""
        try:
            inbox = InboxWriter(self.inbox_path)

            target = recommendation.get("target", "Unknown")
            rationale = recommendation.get("rationale", "")
            # Truncate rationale for notification
            if len(rationale) > 100:
                rationale = rationale[:97] + "..."

            message = f"""**Learning Loop - Layer 3 ADR Draft**

Target: `{target}`
Recommendation ID: {rec_id}
Reason: {rationale}

Draft location: `{adr_path}`

**Action Required:** Review and approve/reject the ADR draft."""

            inbox.log(
                category="INFO",
                message=message,
                action=f"Review {adr_path}"
            )
        except Exception as e:
            logger.warning(f"Failed to notify HD about Layer 3 draft: {e}")

    def _log_draft_to_journal(
        self,
        journal_path: str,
        rec_id: str,
        recommendation: Dict[str, Any],
        adr_path: str
    ) -> None:
        """Log Layer 3 draft creation to learning journal.

        Appends a draft entry to the learning journal YAML file for
        audit trail purposes per ADR-023.
        """
        import yaml

        journal_file = Path(journal_path)
        journal_file.parent.mkdir(parents=True, exist_ok=True)

        # Load existing journal or create new
        if journal_file.exists():
            try:
                with journal_file.open('r') as f:
                    journal_data = yaml.safe_load(f) or {}
            except Exception:
                journal_data = {}
        else:
            journal_data = {"version": 1, "drafts": []}

        # Ensure drafts list exists
        if "drafts" not in journal_data:
            journal_data["drafts"] = []

        # Add draft entry
        draft_entry = {
            "id": rec_id,
            "timestamp": datetime.now().isoformat(),
            "layer": 3,
            "status": "draft",
            "adr_path": adr_path,
            "target": recommendation.get("target", ""),
            "category": recommendation.get("category", "investigation"),
            "pattern_id": recommendation.get("pattern_id"),
        }
        journal_data["drafts"].append(draft_entry)

        # Save journal
        with journal_file.open('w') as f:
            yaml.safe_dump(journal_data, default_flow_style=False, stream=f)