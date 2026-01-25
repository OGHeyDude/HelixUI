import copy
import datetime
from typing import Any, Dict


class MetricsCapture:
    """Captures timeouts, retries, thresholds at task start.

    Creates immutable snapshots of task configuration at execution time.
    Each snapshot is a deep copy, ensuring complete isolation from the
    original config and from other snapshots.
    """

    REQUIRED_FIELDS = {"timeout", "max_retries", "thresholds"}

    def capture_snapshot(self, task_id: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """Capture an immutable snapshot of task configuration.

        Args:
            task_id: Unique task identifier.
            config: Configuration dict with timeout, max_retries, thresholds.

        Returns:
            Dict with task_id, timestamp, and deep-copied config_snapshot.

        Raises:
            ValueError: If required fields are missing from config.

        Note:
            Uses deep copy to ensure the snapshot is completely isolated.
            Modifications to the original config or to the returned snapshot
            will not affect each other.
        """
        if not self.REQUIRED_FIELDS.issubset(config):
            raise ValueError("Missing mandatory configuration fields")

        return {
            "task_id": task_id,
            "timestamp": datetime.datetime.now().isoformat(),
            "config_snapshot": copy.deepcopy(config)
        }