"""Security-headers middleware.

Defaults are sane for a browser-facing JSON API behind an ingress that
already terminates TLS. Adjust the CSP for HTML-serving routes.

The behaviour matches what `securityheaders.com` would flag as "A" rating
when paired with an ingress that adds HSTS at the L7 layer.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp


@dataclass
class SecurityConfig:
    """Tunable knobs for the security headers middleware."""

    # HSTS: only added when behind TLS. Ingress should already add this,
    # but adding it at the app layer too is defence-in-depth.
    enable_hsts: bool = True
    hsts_max_age: int = 31_536_000  # 1 year
    hsts_include_subdomains: bool = True
    hsts_preload: bool = False  # opt-in for the preload list

    # Content-Security-Policy. The default is restrictive enough for a
    # JSON-only API. Frontends that serve HTML override this.
    csp: str = "default-src 'none'; frame-ancestors 'none'"

    # Referrer-Policy. `no-referrer` is the safest default for an API.
    referrer_policy: str = "no-referrer"

    # Permissions-Policy. Disable everything by default; opt back in per route.
    permissions_policy: str = (
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
        "magnetometer=(), microphone=(), payment=(), usb=()"
    )

    # Header names callers may need to whitelist on their CDN/ingress.
    extra: dict[str, str] = field(default_factory=dict)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, config: SecurityConfig | None = None) -> None:
        super().__init__(app)
        self.config = config or SecurityConfig()

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        response: Response = await call_next(request)
        h = response.headers

        # Browsers honour HSTS only over HTTPS; emit unconditionally and
        # trust the browser to ignore it on plain HTTP. Production traffic
        # arrives over TLS via ingress.
        if self.config.enable_hsts:
            parts = [f"max-age={self.config.hsts_max_age}"]
            if self.config.hsts_include_subdomains:
                parts.append("includeSubDomains")
            if self.config.hsts_preload:
                parts.append("preload")
            h["Strict-Transport-Security"] = "; ".join(parts)

        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Content-Security-Policy"] = self.config.csp
        h["Referrer-Policy"] = self.config.referrer_policy
        h["Permissions-Policy"] = self.config.permissions_policy

        for name, value in self.config.extra.items():
            h[name] = value

        return response
