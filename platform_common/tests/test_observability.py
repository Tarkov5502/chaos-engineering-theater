"""Tests for the JSON logger and traceparent middleware."""
from __future__ import annotations

import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_common.observability.correlation import CorrelationIdMiddleware
from platform_common.observability.logging import JsonFormatter, configure
from platform_common.observability.traceparent import (
    HEADER,
    TraceContext,
    TraceparentMiddleware,
    current,
    encode,
    parse,
)


def _capture_log(logger_name: str, level: int = logging.INFO):
    buf: list[str] = []
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(service="test"))
    # Redirect writes into our buffer.
    handler.emit = lambda record: buf.append(handler.format(record))  # type: ignore[assignment]
    log = logging.getLogger(logger_name)
    log.addHandler(handler)
    log.setLevel(level)
    return log, buf, handler


def test_json_formatter_emits_required_fields() -> None:
    log, buf, _ = _capture_log("t1")
    log.info("hello world", extra={"k": "v"})
    record = json.loads(buf[-1])
    assert record["msg"] == "hello world"
    assert record["level"] == "INFO"
    assert record["service"] == "test"
    assert record["k"] == "v"
    assert record["logger"] == "t1"
    assert record["ts"].endswith("Z")


def test_traceparent_parse_round_trip() -> None:
    ctx = TraceContext(trace_id="a" * 32, span_id="b" * 16, flags=1)
    parsed = parse(encode(ctx))
    assert parsed == ctx


@pytest.mark.parametrize(
    "header",
    [
        "garbage",
        "01-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb-01",  # wrong version
        "00-zzzz-bbbbbbbbbbbbbbbb-01",                                # malformed trace id
        "00-" + "0" * 32 + "-bbbbbbbbbbbbbbbb-01",                    # zero trace id
        "00-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-" + "0" * 16 + "-01",    # zero span id
    ],
)
def test_traceparent_parse_rejects_invalid(header: str) -> None:
    assert parse(header) is None


def test_traceparent_middleware_adopts_incoming() -> None:
    app = FastAPI()
    app.add_middleware(TraceparentMiddleware)

    @app.get("/x")
    def x() -> dict[str, str | None]:
        ctx = current()
        return {"trace_id": ctx.trace_id if ctx else None}

    incoming = "00-" + ("a" * 32) + "-" + ("b" * 16) + "-01"
    client = TestClient(app)
    r = client.get("/x", headers={HEADER: incoming})
    assert r.json()["trace_id"] == "a" * 32
    # The response echoes a fresh span on the same trace.
    out_header = r.headers[HEADER]
    parsed_out = parse(out_header)
    assert parsed_out is not None
    assert parsed_out.trace_id == "a" * 32
    assert parsed_out.span_id != "b" * 16


def test_traceparent_middleware_mints_when_absent() -> None:
    app = FastAPI()
    app.add_middleware(TraceparentMiddleware)

    @app.get("/x")
    def x() -> dict[str, str | None]:
        ctx = current()
        return {"trace_id": ctx.trace_id if ctx else None}

    client = TestClient(app)
    r = client.get("/x")
    body = r.json()
    assert body["trace_id"]
    assert HEADER in r.headers


def test_configure_replaces_handlers() -> None:
    root = logging.getLogger()
    before = len(root.handlers)
    configure(level=logging.WARNING, service="svc-x")
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, JsonFormatter)
    # Restore so subsequent tests aren't surprised.
    for h in list(root.handlers):
        root.removeHandler(h)
    root.setLevel(logging.WARNING)
    # Re-establish a default-ish handler so other tests have somewhere to log.
    root.addHandler(logging.StreamHandler())
    _ = before
