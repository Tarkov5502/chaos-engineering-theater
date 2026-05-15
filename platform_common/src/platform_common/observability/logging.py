"""Structured JSON logging with correlation + trace context auto-injection.

Every log line gets:
  * `ts`           ISO-8601 UTC timestamp
  * `level`        log level
  * `logger`       name of the logger
  * `service`      service-name from PLATFORM_SERVICE env (set by Helm)
  * `cid`          correlation id from `observability.correlation.current()`
  * `trace_id`     W3C traceparent trace id, if a traceparent is in scope
  * `span_id`      W3C traceparent span id, if a traceparent is in scope
  * `msg`          the formatted log message
  * any extra fields the caller passed via `logger.info("msg", extra={"k": v})`

JSON shape stays compatible with Loki / Azure Container Insights / Datadog
without further parsing rules.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from typing import Any

from .correlation import current as current_cid
from .traceparent import current as current_trace

_STD_FIELDS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process",
}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str | None = None) -> None:
        super().__init__()
        self.service = service or os.getenv("PLATFORM_SERVICE", "unknown")

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
                  + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "service": self.service,
            "msg": record.getMessage(),
        }
        cid = current_cid()
        if cid:
            payload["cid"] = cid
        trace = current_trace()
        if trace is not None:
            payload["trace_id"] = trace.trace_id
            payload["span_id"] = trace.span_id

        # Anything the caller passed via `extra=` shows up as a custom attr.
        for key, value in record.__dict__.items():
            if key in _STD_FIELDS or key.startswith("_"):
                continue
            if key in payload:
                continue
            try:
                json.dumps(value)
            except (TypeError, ValueError):
                value = repr(value)
            payload[key] = value

        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = record.stack_info

        return json.dumps(payload, separators=(",", ":"))


def configure(*, level: int = logging.INFO, service: str | None = None) -> None:
    """Replace any pre-existing handlers with one JSON handler on stdout.

    Call this once at service startup, before constructing the FastAPI app.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service=service))
    root = logging.getLogger()
    # Wipe whatever basicConfig set up; we want a clean shape.
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
    # Tame the noise sources — uvicorn.access in particular is redundant
    # when we have our own request-log middleware.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
