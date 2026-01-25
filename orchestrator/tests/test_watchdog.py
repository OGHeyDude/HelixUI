"""Tests for the Watchdog observability module.

Tests stuck task detection, resource monitoring, proxy health checks,
and INBOX.md alert writing.
"""

import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.observability.watchdog import Alert, Watchdog


class TestAlert:
    """Tests for the Alert dataclass."""

    def test_alert_creation_minimal(self):
        """Alert can be created with minimal required fields."""
        alert = Alert(
            severity="WARN",
            category="STUCK_TASK",
            message="Test message",
        )
        assert alert.severity == "WARN"
        assert alert.category == "STUCK_TASK"
        assert alert.message == "Test message"
        assert alert.task_id is None
        assert alert.details is None
        assert alert.action is None
        assert isinstance(alert.timestamp, datetime)

    def test_alert_creation_full(self):
        """Alert can be created with all fields."""
        now = datetime.now()
        alert = Alert(
            severity="ERROR",
            category="RESOURCE",
            message="Disk full",
            task_id="TASK-001",
            timestamp=now,
            details={"path": "/", "usage": 90},
            action="Free disk space",
        )
        assert alert.severity == "ERROR"
        assert alert.category == "RESOURCE"
        assert alert.task_id == "TASK-001"
        assert alert.timestamp == now
        assert alert.details == {"path": "/", "usage": 90}
        assert alert.action == "Free disk space"


class TestWatchdogInit:
    """Tests for Watchdog initialization."""

    def test_default_init(self):
        """Watchdog initializes with defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog.inbox_path == Path(tmpdir) / ".claude/PM/INBOX.md"
            assert len(watchdog._alerted_tasks) == 0
            assert len(watchdog._alerted_resources) == 0
            assert len(watchdog._alerted_proxies) == 0

    def test_custom_inbox_path(self):
        """Watchdog accepts custom inbox path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(
                inbox_path="custom/INBOX.md",
                project_root=tmpdir,
            )
            assert watchdog.inbox_path == Path(tmpdir) / "custom/INBOX.md"

    def test_thresholds_defined(self):
        """Watchdog has expected threshold constants.

        QUIET MODE (B7): Thresholds tuned for reduced INBOX noise.
        """
        assert Watchdog.STUCK_THRESHOLD_MINS == 30
        assert Watchdog.DISK_WARN_THRESHOLD == 70
        assert Watchdog.DISK_CRITICAL_THRESHOLD == 85  # Renamed from DISK_FAIL_THRESHOLD
        assert "worktree" in Watchdog.STAGE_THRESHOLDS
        assert "tdd_green" in Watchdog.STAGE_THRESHOLDS
        assert "qa" in Watchdog.STAGE_THRESHOLDS


class TestCheckStuck:
    """Tests for stuck task detection."""

    def test_task_not_stuck(self):
        """No alert when task is within threshold."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 10 minutes ago - within 20 min threshold for tdd_green (QUIET MODE B7)
            stage_start = datetime.now() - timedelta(minutes=10)

            alert = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)

            assert alert is None

    def test_task_stuck_warn(self):
        """WARN alert when task exceeds threshold."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 25 minutes ago - exceeds 20 min threshold for tdd_green (QUIET MODE B7)
            stage_start = datetime.now() - timedelta(minutes=25)

            alert = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)

            assert alert is not None
            assert alert.severity == "WARN"
            assert alert.category == "STUCK_TASK"
            assert "TASK-001" in alert.message
            assert "tdd_green" in alert.message
            assert alert.task_id == "TASK-001"
            assert alert.details["stage"] == "tdd_green"
            assert alert.action is not None

    def test_task_stuck_error(self):
        """ERROR alert when task exceeds 2x threshold."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 45 minutes ago - exceeds 2x the 20 min threshold (QUIET MODE B7)
            stage_start = datetime.now() - timedelta(minutes=45)

            alert = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)

            assert alert is not None
            assert alert.severity == "ERROR"

    def test_no_duplicate_alerts(self):
        """Same task+stage only alerts once."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 25 minutes - exceeds 20 min threshold (QUIET MODE B7)
            stage_start = datetime.now() - timedelta(minutes=25)

            alert1 = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)
            alert2 = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)

            assert alert1 is not None
            assert alert2 is None  # Duplicate suppressed

    def test_different_stages_alert_separately(self):
        """Different stages for same task can alert."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 25 minutes - exceeds both tdd_green (20min) and qa (15min) thresholds
            stage_start = datetime.now() - timedelta(minutes=25)

            alert1 = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)
            alert2 = watchdog.check_stuck("TASK-001", "qa", stage_start)

            assert alert1 is not None
            assert alert2 is not None

    def test_uses_default_threshold_for_unknown_stage(self):
        """Unknown stage uses STUCK_THRESHOLD_MINS."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            # 25 minutes - under 30 min default threshold
            stage_start = datetime.now() - timedelta(minutes=25)

            alert = watchdog.check_stuck("TASK-001", "unknown_stage", stage_start)
            assert alert is None

            # 35 minutes - over 30 min default threshold
            stage_start = datetime.now() - timedelta(minutes=35)
            alert = watchdog.check_stuck("TASK-002", "unknown_stage", stage_start)
            assert alert is not None


class TestCheckResources:
    """Tests for resource monitoring."""

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_ok(self, mock_disk_usage):
        """No alert when disk usage is low."""
        mock_disk_usage.return_value = MagicMock(
            total=100 * 1024**3,  # 100 GB
            used=50 * 1024**3,  # 50 GB
            free=50 * 1024**3,  # 50 GB
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.check_resources()

            assert len(alerts) == 0

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_warn(self, mock_disk_usage):
        """WARN alert when disk usage exceeds 70%."""
        mock_disk_usage.return_value = MagicMock(
            total=100 * 1024**3,  # 100 GB
            used=75 * 1024**3,  # 75 GB (75%)
            free=25 * 1024**3,  # 25 GB
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.check_resources()

            # Should get alerts for / and /tmp
            assert len(alerts) >= 1
            warn_alerts = [a for a in alerts if a.severity == "WARN"]
            assert len(warn_alerts) >= 1
            assert warn_alerts[0].category == "RESOURCE"

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_error(self, mock_disk_usage):
        """ERROR alert when disk usage exceeds 85%."""
        mock_disk_usage.return_value = MagicMock(
            total=100 * 1024**3,  # 100 GB
            used=90 * 1024**3,  # 90 GB (90%)
            free=10 * 1024**3,  # 10 GB
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.check_resources()

            error_alerts = [a for a in alerts if a.severity == "ERROR"]
            assert len(error_alerts) >= 1

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_check_no_duplicates(self, mock_disk_usage):
        """Same disk issue only alerts once."""
        mock_disk_usage.return_value = MagicMock(
            total=100 * 1024**3,
            used=75 * 1024**3,
            free=25 * 1024**3,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)

            alerts1 = watchdog.check_resources()
            alerts2 = watchdog.check_resources()

            assert len(alerts1) >= 1
            assert len(alerts2) == 0  # Duplicates suppressed

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_check_oserror_returns_info_alert(self, mock_disk_usage):
        """OSError from disk_usage returns INFO alert instead of crashing."""
        mock_disk_usage.side_effect = OSError("Permission denied")

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)

            # _check_disk is called internally by check_resources for "/" and "/tmp"
            alert = watchdog._check_disk("/test/path", "test_label")

            assert alert is not None
            assert alert.severity == "INFO"
            assert alert.category == "RESOURCE"
            assert "Cannot check disk usage" in alert.message
            assert "/test/path" in alert.message
            assert alert.details["path"] == "/test/path"
            assert "Permission denied" in alert.details["error"]

    @patch("orchestrator.observability.watchdog.shutil.disk_usage")
    def test_disk_check_oserror_no_duplicate_alerts(self, mock_disk_usage):
        """OSError alert only generated once per path."""
        mock_disk_usage.side_effect = OSError("Permission denied")

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)

            alert1 = watchdog._check_disk("/test/path", "test_label")
            alert2 = watchdog._check_disk("/test/path", "test_label")

            assert alert1 is not None
            assert alert2 is None  # Duplicate suppressed


class TestCheckProxies:
    """Tests for proxy health checks."""

    @patch("orchestrator.observability.watchdog.Watchdog._check_port")
    def test_all_proxies_ok(self, mock_check_port):
        """No alerts when all proxies respond."""
        mock_check_port.return_value = True

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.check_proxies()

            assert len(alerts) == 0

    @patch("orchestrator.observability.watchdog.Watchdog._check_port")
    def test_proxy_down(self, mock_check_port):
        """ERROR alert when proxy not responding."""
        mock_check_port.return_value = False

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.check_proxies()

            # Should alert for flash, pro, opus
            assert len(alerts) == 3
            for alert in alerts:
                assert alert.severity == "ERROR"
                assert alert.category == "PROXY"

    @patch("orchestrator.observability.watchdog.Watchdog._check_port")
    def test_proxy_alert_no_duplicates(self, mock_check_port):
        """Same proxy issue only alerts once."""
        mock_check_port.return_value = False

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)

            alerts1 = watchdog.check_proxies()
            alerts2 = watchdog.check_proxies()

            assert len(alerts1) == 3
            assert len(alerts2) == 0  # Duplicates suppressed

    @patch("orchestrator.observability.watchdog.Watchdog._check_port")
    def test_proxy_recovery_clears_alert(self, mock_check_port):
        """Proxy coming back up clears alert tracking."""
        mock_check_port.return_value = False

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)

            # First check - proxies down
            alerts1 = watchdog.check_proxies()
            assert len(alerts1) == 3

            # Proxy comes back up
            mock_check_port.return_value = True
            alerts2 = watchdog.check_proxies()
            assert len(alerts2) == 0

            # Goes down again - should alert again
            mock_check_port.return_value = False
            alerts3 = watchdog.check_proxies()
            assert len(alerts3) == 3


class TestHorizontalRuleDetection:
    """Tests for _is_horizontal_rule helper."""

    def test_standard_dashes(self):
        """Detects standard dash horizontal rule."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("---") is True
            assert watchdog._is_horizontal_rule("----") is True
            assert watchdog._is_horizontal_rule("----------") is True

    def test_standard_asterisks(self):
        """Detects asterisk horizontal rule."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("***") is True
            assert watchdog._is_horizontal_rule("****") is True

    def test_standard_underscores(self):
        """Detects underscore horizontal rule."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("___") is True
            assert watchdog._is_horizontal_rule("____") is True

    def test_spaced_hr(self):
        """Detects HR with spaces between chars."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("- - -") is True
            assert watchdog._is_horizontal_rule("* * *") is True
            assert watchdog._is_horizontal_rule("_ _ _") is True

    def test_rejects_short(self):
        """Rejects lines that are too short."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("--") is False
            assert watchdog._is_horizontal_rule("-") is False
            assert watchdog._is_horizontal_rule("") is False

    def test_rejects_mixed(self):
        """Rejects mixed characters."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("-*-") is False
            assert watchdog._is_horizontal_rule("---*") is False

    def test_rejects_text(self):
        """Rejects regular text."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            assert watchdog._is_horizontal_rule("some text") is False
            assert watchdog._is_horizontal_rule("## Header") is False


class TestAlertInbox:
    """Tests for INBOX.md writing."""

    def test_creates_inbox_file(self):
        """Creates INBOX.md if it doesn't exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(
                inbox_path="test/INBOX.md",
                project_root=tmpdir,
            )
            alert = Alert(
                severity="WARN",
                category="STUCK_TASK",
                message="Test alert",
            )

            watchdog.alert_inbox(alert)

            inbox_path = Path(tmpdir) / "test/INBOX.md"
            assert inbox_path.exists()

    def test_writes_alert_content(self):
        """Alert is written with correct format."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(
                inbox_path="INBOX.md",
                project_root=tmpdir,
            )
            alert = Alert(
                severity="ERROR",
                category="RESOURCE",
                message="Disk full at 90%",
                task_id="TASK-001",
                details={"path": "/", "usage": 90},
                action="Free disk space",
            )

            watchdog.alert_inbox(alert)

            content = (Path(tmpdir) / "INBOX.md").read_text()
            assert "[WATCHDOG_RESOURCE]" in content
            assert "**Severity:** ERROR" in content
            assert "**Task:** TASK-001" in content
            assert "**Message:** Disk full at 90%" in content
            assert "**Details:**" in content
            assert "path=/" in content
            assert "**Action:** Free disk space" in content

    def test_appends_to_date_section(self):
        """Multiple alerts append to same date section."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(
                inbox_path="INBOX.md",
                project_root=tmpdir,
            )
            alert1 = Alert(
                severity="WARN",
                category="STUCK_TASK",
                message="First alert",
            )
            alert2 = Alert(
                severity="ERROR",
                category="RESOURCE",
                message="Second alert",
            )

            watchdog.alert_inbox(alert1)
            watchdog.alert_inbox(alert2)

            content = (Path(tmpdir) / "INBOX.md").read_text()
            # Should only have one date header
            today = datetime.now().strftime("%Y-%m-%d")
            assert content.count(f"## {today}") == 1
            # Both alerts should be present
            assert "First alert" in content
            assert "Second alert" in content

    def test_handles_alternative_hr_formats(self):
        """Handles asterisk and underscore HRs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create INBOX with asterisk HR
            inbox_path = Path(tmpdir) / "INBOX.md"
            inbox_path.write_text("# INBOX\n\nHeader text.\n\n***\n")

            watchdog = Watchdog(
                inbox_path="INBOX.md",
                project_root=tmpdir,
            )
            alert = Alert(
                severity="INFO",
                category="TEST",
                message="Test with asterisk HR",
            )

            watchdog.alert_inbox(alert)

            content = inbox_path.read_text()
            assert "Test with asterisk HR" in content
            # Date header should be after HR
            today = datetime.now().strftime("%Y-%m-%d")
            assert f"## {today}" in content

    def test_handles_malformed_inbox(self):
        """Gracefully handles INBOX without HR marker."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create INBOX without HR
            inbox_path = Path(tmpdir) / "INBOX.md"
            inbox_path.write_text("# INBOX\n\nJust some text, no HR.\n")

            watchdog = Watchdog(
                inbox_path="INBOX.md",
                project_root=tmpdir,
            )
            alert = Alert(
                severity="INFO",
                category="TEST",
                message="Test fallback",
            )

            watchdog.alert_inbox(alert)

            content = inbox_path.read_text()
            assert "Test fallback" in content
            # Should still add date section at end
            today = datetime.now().strftime("%Y-%m-%d")
            assert f"## {today}" in content

    @patch("builtins.open", side_effect=IOError("Disk write failed"))
    def test_alert_inbox_ioerror_silent_fail(self, mock_open):
        """IOError during file write silently fails without crashing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create directory structure but mock will fail on write
            inbox_dir = Path(tmpdir) / "test"
            inbox_dir.mkdir(parents=True)
            inbox_path = inbox_dir / "INBOX.md"
            inbox_path.write_text("# INBOX\n\n---\n")

            watchdog = Watchdog(
                inbox_path="test/INBOX.md",
                project_root=tmpdir,
            )
            alert = Alert(
                severity="ERROR",
                category="TEST",
                message="This should not crash",
            )

            # Should not raise - silent fail behavior
            watchdog.alert_inbox(alert)  # No exception raised

            # Verify method completed without error
            assert True  # Reached here = success


class TestRunChecks:
    """Tests for the main run_checks method."""

    @patch("orchestrator.observability.watchdog.Watchdog.check_proxies")
    @patch("orchestrator.observability.watchdog.Watchdog.check_resources")
    def test_runs_all_checks(self, mock_resources, mock_proxies):
        """run_checks executes all check methods."""
        mock_resources.return_value = []
        mock_proxies.return_value = []

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.run_checks()

            mock_resources.assert_called_once()
            mock_proxies.assert_called_once()
            assert alerts == []

    @patch("orchestrator.observability.watchdog.Watchdog.check_proxies")
    @patch("orchestrator.observability.watchdog.Watchdog.check_resources")
    @patch("orchestrator.observability.watchdog.Watchdog.check_stuck")
    def test_runs_stuck_check_when_task_provided(
        self, mock_stuck, mock_resources, mock_proxies
    ):
        """run_checks includes stuck check when task info provided."""
        mock_stuck.return_value = None
        mock_resources.return_value = []
        mock_proxies.return_value = []

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            stage_start = datetime.now()

            watchdog.run_checks(
                current_task_id="TASK-001",
                current_stage="tdd_green",
                stage_start=stage_start,
            )

            mock_stuck.assert_called_once_with("TASK-001", "tdd_green", stage_start)

    @patch("orchestrator.observability.watchdog.Watchdog.check_proxies")
    @patch("orchestrator.observability.watchdog.Watchdog.check_resources")
    @patch("orchestrator.observability.watchdog.Watchdog.alert_inbox")
    def test_writes_alerts_to_inbox(self, mock_inbox, mock_resources, mock_proxies):
        """run_checks writes all alerts to INBOX."""
        alert1 = Alert(severity="WARN", category="RESOURCE", message="Disk warn")
        alert2 = Alert(severity="ERROR", category="PROXY", message="Proxy down")
        mock_resources.return_value = [alert1]
        mock_proxies.return_value = [alert2]

        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            alerts = watchdog.run_checks()

            assert len(alerts) == 2
            assert mock_inbox.call_count == 2


class TestClearMethods:
    """Tests for alert clearing methods."""

    def test_clear_task_alerts(self):
        """clear_task_alerts removes tracking for specific task."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            stage_start = datetime.now() - timedelta(minutes=20)

            # Generate alerts for two tasks
            watchdog.check_stuck("TASK-001", "tdd_green", stage_start)
            watchdog.check_stuck("TASK-002", "tdd_green", stage_start)

            # Clear one task
            watchdog.clear_task_alerts("TASK-001")

            # TASK-001 can alert again
            alert = watchdog.check_stuck("TASK-001", "tdd_green", stage_start)
            assert alert is not None

            # TASK-002 still suppressed
            alert = watchdog.check_stuck("TASK-002", "tdd_green", stage_start)
            assert alert is None

    def test_clear_resource_alerts(self):
        """clear_resource_alerts removes resource tracking."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            watchdog._alerted_resources.add("disk:root")

            watchdog.clear_resource_alerts()

            assert len(watchdog._alerted_resources) == 0

    def test_clear_proxy_alerts(self):
        """clear_proxy_alerts removes proxy tracking."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            watchdog._alerted_proxies.add("flash")

            watchdog.clear_proxy_alerts()

            assert len(watchdog._alerted_proxies) == 0

    def test_reset(self):
        """reset clears all tracking."""
        with tempfile.TemporaryDirectory() as tmpdir:
            watchdog = Watchdog(project_root=tmpdir)
            watchdog._alerted_tasks.add("TASK-001:tdd_green")
            watchdog._alerted_resources.add("disk:root")
            watchdog._alerted_proxies.add("flash")

            watchdog.reset()

            assert len(watchdog._alerted_tasks) == 0
            assert len(watchdog._alerted_resources) == 0
            assert len(watchdog._alerted_proxies) == 0
