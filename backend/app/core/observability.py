from datetime import datetime, timezone
import json
import logging
import threading
import time
import uuid
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

_SENSITIVE_KEY_PARTS = ("password", "token", "secret", "authorization", "otp", "mfa", "cookie", "api_key")


def redact_sensitive(data: Any) -> Any:
    """Recursively mask sensitive fields before emitting structured logs."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(part in key_lower for part in _SENSITIVE_KEY_PARTS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_sensitive(v)
        return sanitized
    if isinstance(data, list):
        return [redact_sensitive(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_sensitive(item) for item in data)
    return data


class StructuredJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_context = getattr(record, "context", None)
        if isinstance(extra_context, dict):
            payload.update(redact_sensitive(extra_context))
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(payload, default=str)


def get_logger(name: str = "cmrl_itam") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(logging.INFO)
    return logger


def log_structured(logger: logging.Logger, level: int, message: str, **context: Any) -> None:
    logger.log(level, message, extra={"context": context})


class OperationalMonitor:
    """Lightweight in-process monitoring hooks for API errors, DB errors, notifications, and jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = datetime.now(timezone.utc)
        self.total_requests = 0
        self.server_error_count = 0
        self.auth_failure_count = 0
        self.db_error_count = 0
        self.notification_failure_count = 0
        self.scheduler_failure_count = 0
        self.last_error_at: datetime | None = None
        self.last_error_category: str | None = None
        self.last_error_summary: str | None = None

    def record_request(self, status_code: int) -> None:
        with self._lock:
            self.total_requests += 1
            if status_code >= 500:
                self.server_error_count += 1
            elif status_code in (401, 403, 423, 429):
                self.auth_failure_count += 1

    def record_failure(self, category: str, summary: str) -> None:
        with self._lock:
            self.last_error_at = datetime.now(timezone.utc)
            self.last_error_category = category
            self.last_error_summary = summary[:300]
            if category == "DATABASE":
                self.db_error_count += 1
            elif category == "NOTIFICATION":
                self.notification_failure_count += 1
            elif category == "SCHEDULER":
                self.scheduler_failure_count += 1
            else:
                self.server_error_count += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            uptime_seconds = int((datetime.now(timezone.utc) - self.started_at).total_seconds())
            return {
                "started_at": self.started_at.isoformat(),
                "uptime_seconds": uptime_seconds,
                "total_requests": self.total_requests,
                "server_error_count": self.server_error_count,
                "auth_failure_count": self.auth_failure_count,
                "db_error_count": self.db_error_count,
                "notification_failure_count": self.notification_failure_count,
                "scheduler_failure_count": self.scheduler_failure_count,
                "last_error_at": self.last_error_at.isoformat() if self.last_error_at else None,
                "last_error_category": self.last_error_category,
                "last_error_summary": self.last_error_summary,
            }


monitor = OperationalMonitor()
app_logger = get_logger("cmrl_itam")


class SecurityHeadersAndLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        start = time.perf_counter()
        client_ip = request.client.host if request.client else None

        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            monitor.record_failure("SERVER", f"{request.method} {request.url.path}: {type(exc).__name__}")
            log_structured(
                app_logger,
                logging.ERROR,
                "Unhandled request exception",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                client_ip=client_ip,
                duration_ms=duration_ms,
                error=type(exc).__name__,
            )
            raise

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        monitor.record_request(response.status_code)

        # Apply security headers without leaking sensitive headers/bodies
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        if request.url.path.startswith("/api/auth"):
            response.headers["Cache-Control"] = "no-store"

        if not request.url.path.startswith(("/assets", "/static")):
            level = logging.WARNING if response.status_code >= 400 else logging.INFO
            log_structured(
                app_logger,
                level,
                "HTTP request processed",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                client_ip=client_ip,
            )
        return response
