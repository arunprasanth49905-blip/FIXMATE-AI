"""Centralized logging configuration with secret redaction."""

import logging
import re
import sys
from typing import Optional


_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*['\"]?([^\s'\",;]+)"),
]


class SecretRedactionFilter(logging.Filter):
    """Redact potential API keys and secret patterns from log records."""

    def __init__(self, secret_values: Optional[list[str]] = None) -> None:
        super().__init__()
        self._secrets = [s for s in (secret_values or []) if s and len(s) >= 6]

    def _redact(self, text: str) -> str:
        sanitized = text
        for secret in self._secrets:
            if secret in sanitized:
                sanitized = sanitized.replace(secret, "[REDACTED]")
        sanitized = _SECRET_PATTERNS[0].sub("[REDACTED_GOOGLE_KEY]", sanitized)
        sanitized = _SECRET_PATTERNS[1].sub(r"\1=[REDACTED]", sanitized)
        return sanitized

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: self._redact(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    self._redact(a) if isinstance(a, str) else a for a in record.args
                )
        return True


def setup_logging(log_level: str = "INFO", secrets: Optional[list[str]] = None) -> None:
    """Configure root and application loggers consistently."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.addFilter(SecretRedactionFilter(secrets))

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for uvicorn_logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(uvicorn_logger_name)
        uv_logger.handlers.clear()
        uv_logger.addHandler(handler)
        uv_logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger."""
    return logging.getLogger(name)
