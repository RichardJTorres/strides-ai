"""Request hardening for running the app on a server.

``CrossSiteGuard`` refuses any state-changing request that another website started in the
athlete's browser (CSRF). Several endpoints take form fields or query parameters, which a page on
another site can send without a CORS preflight, and the browser would attach the app's cookies
(the login session, or an access layer's such as Cloudflare Access). The UI is served from the
same origin as the API (or proxied by Vite in development), so its own requests always pass.
Requests from scripts and tests send neither header and pass too: they carry no browser cookies.

Every response also gets ``X-Content-Type-Options: nosniff``, so the browser never reads an
uploaded file as something other than its declared type.
"""

import json
from urllib.parse import urlsplit

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


def is_cross_site(scope) -> bool:
    """True when a browser says this request came from another site.

    ``Sec-Fetch-Site`` is sent by every current browser and cannot be set by a page. Without it,
    fall back to comparing ``Origin`` with ``Host``.
    """
    fetch_site = _header(scope, b"sec-fetch-site")
    if fetch_site is not None:
        # "same-site" (a sibling subdomain) is refused too: the UI is always served same-origin.
        return fetch_site not in ("same-origin", "none")
    origin = _header(scope, b"origin")
    if origin is None:
        return False
    host = _header(scope, b"host")
    return origin == "null" or host is None or urlsplit(origin).netloc.lower() != host.lower()


class CrossSiteGuard:
    """Pure ASGI (not BaseHTTPMiddleware) so chat's SSE stream passes through untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] not in SAFE_METHODS and is_cross_site(scope):
            body = json.dumps({"detail": "Cross-site request refused"}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"x-content-type-options", b"nosniff"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        async def send_nosniff(message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k != b"x-content-type-options"
                ]
                headers.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": headers}
            await send(message)

        return await self.app(scope, receive, send_nosniff)
