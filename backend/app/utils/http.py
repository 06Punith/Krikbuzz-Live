from __future__ import annotations

from fastapi import Request


def client_ip(request: Request, *, trust_proxy: bool) -> str:
    """Resolve the caller IP, honouring X-Forwarded-For only when configured.

    Trusting the header unconditionally would let any client spoof its identity
    and bypass IP-based rate limits.
    """
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
    return request.client.host if request.client else "unknown"
