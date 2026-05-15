"""RFC 7807 Problem Details for HTTP APIs.

Every public service returns errors in this shape so the gateway can
forward them verbatim and clients can rely on one error grammar. The
body is JSON with media-type `application/problem+json`.

Example:

    {
        "type": "https://platform.example.com/problems/rate-limited",
        "title": "Too Many Requests",
        "status": 429,
        "detail": "Per-IP limit of 100/min exceeded.",
        "instance": "/api/v1/tasks",
        "retry_after_sec": 27.4
    }
"""
from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

PROBLEM_MEDIA_TYPE = "application/problem+json"


def problem(
    *,
    status: int,
    title: str,
    detail: str | None = None,
    type_uri: str = "about:blank",
    instance: str | None = None,
    extras: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build a Problem Details response.

    `type_uri` defaults to `about:blank`, which RFC 7807 explicitly allows
    and indicates "no further information." Services that want their
    errors to be machine-classified should provide a stable URI per
    problem class.
    """
    body: dict[str, Any] = {"type": type_uri, "title": title, "status": status}
    if detail is not None:
        body["detail"] = detail
    if instance is not None:
        body["instance"] = instance
    if extras:
        for k, v in extras.items():
            # Don't allow callers to overwrite the standard fields by accident.
            if k in body:
                raise ValueError(f"extras key {k!r} conflicts with a reserved field")
            body[k] = v
    return JSONResponse(status_code=status, content=body, media_type=PROBLEM_MEDIA_TYPE)


def from_request(
    request: Request,
    *,
    status: int,
    title: str,
    detail: str | None = None,
    type_uri: str = "about:blank",
    extras: dict[str, Any] | None = None,
) -> JSONResponse:
    """Convenience wrapper that auto-fills `instance` from the request path."""
    return problem(
        status=status,
        title=title,
        detail=detail,
        type_uri=type_uri,
        instance=request.url.path,
        extras=extras,
    )
