"""Structured logging configuration for H-Conductor."""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import IO

LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_FILE = "orchestrator.log"
MAX_BYTES = 10 * 1024 * 1024  # 10 MB
BACKUP_COUNT = 3


class JsonFormatter(logging.Formatter):
    """JSON log formatter for production environments."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "module": record.module,
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)


class TextFormatter(logging.Formatter):
    """Human-readable log formatter for development."""

    def __init__(self) -> None:
        fmt = "%(asctime)s | %(levelname)-8s | %(module)s | %(message)s"
        super().__init__(fmt=fmt, datefmt="%Y-%m-%d %H:%M:%S")


def setup_logging(
    stream: IO[str] | None = None,
    file_logging: bool = True,
) -> logging.Logger:
    """Configure and return a logger with structured output.

    Args:
        stream: Output stream for logs. Defaults to sys.stderr.
        file_logging: Enable file logging with rotation. Defaults to True.

    Returns:
        Configured logger instance.

    Environment variables:
        LOG_FORMAT: 'json' for JSON output, 'text' for human-readable (default: text)
        LOG_LEVEL: Logging level (default: INFO)
        LOG_FILE_ENABLED: '0' to disable file logging (default: enabled)
    """
    log_format = os.environ.get("LOG_FORMAT", "text").lower()
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    file_enabled = os.environ.get("LOG_FILE_ENABLED", "1") != "0" and file_logging

    # Use "orchestrator" as parent logger so all orchestrator.* modules inherit
    logger = logging.getLogger("orchestrator")
    logger.setLevel(getattr(logging, log_level, logging.INFO))

    # Clear existing handlers to avoid duplicates on repeated calls
    logger.handlers.clear()

    # Select formatter
    formatter = JsonFormatter() if log_format == "json" else TextFormatter()

    # Console handler (always)
    console_handler = logging.StreamHandler(stream or sys.stderr)
    console_handler.setLevel(getattr(logging, log_level, logging.INFO))
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # File handler with rotation (optional)
    if file_enabled:
        LOG_DIR.mkdir(exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_DIR / LOG_FILE,
            maxBytes=MAX_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setLevel(getattr(logging, log_level, logging.INFO))
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    logger.propagate = False

    return logger
