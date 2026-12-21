from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_API_SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (
        b"permissions-policy",
        b"camera=(), microphone=(), geolocation=(), payment=()",
    ),
    (b"cross-origin-resource-policy", b"same-site"),
)


class SecurityHeadersMiddleware:
    """Defensive headers for API responses.

    Applied only to /api paths so interactive OpenAPI docs (/docs) keep working.
    The SPA receives its own headers/CSP from Nginx.
    """

    def __init__(self, app: ASGIApp, *, path_prefix: str = "/api", hsts: bool = False):
        self.app = app
        self.path_prefix = path_prefix
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith(
            self.path_prefix
        ):
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {name.lower() for name, _ in headers}
                for name, value in _API_SECURITY_HEADERS:
                    if name not in existing:
                        headers.append((name, value))
                if self.hsts and b"strict-transport-security" not in existing:
                    headers.append(
                        (
                            b"strict-transport-security",
                            b"max-age=31536000; includeSubDomains",
                        )
                    )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
