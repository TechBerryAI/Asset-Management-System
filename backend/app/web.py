"""Browser-facing hardening and, in production, serving the built frontend.

In production the API also serves frontend/dist, so the whole app is one origin
on one port and no development server is exposed. Every response carries the
security headers below; HTML pages also get a Content-Security-Policy.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The app loads its own scripts, Google Fonts, and blob: previews of uploaded bills.
# React sets style attributes, which needs 'unsafe-inline' for styles only.
# MapLibre: Carto/OSM raster tiles (img) and optional OpenFreeMap vector tiles (connect).
# tile.openstreetmap.org often returns "Access blocked" tiles for app traffic; Carto is allowed.
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' data: blob: https://*.basemaps.cartocdn.com https://basemaps.cartocdn.com "
        "https://*.tile.openstreetmap.org https://tile.openstreetmap.org "
        "https://tile.openstreetmap.fr https://*.tile.openstreetmap.fr https://tiles.openfreemap.org",
        "frame-src 'self' blob:",
        "child-src 'self' blob:",
        "connect-src 'self' https://tiles.openfreemap.org https://*.basemaps.cartocdn.com "
        "https://basemaps.cartocdn.com https://*.tile.openstreetmap.org https://tile.openstreetmap.org "
        "https://tile.openstreetmap.fr https://*.tile.openstreetmap.fr",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)

BASE_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    # same-origin strips Referer on cross-origin tile requests; OSM then serves
    # "Access blocked" placeholder tiles. Send origin on cross-origin fetches.
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)


class SecurityHeadersMiddleware:
    """Adds security headers to every HTTP response (plain ASGI, so streaming still works)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                extra = list(BASE_HEADERS)
                content_type = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                if content_type.startswith(b"text/html"):
                    extra.append((b"content-security-policy", CONTENT_SECURITY_POLICY.encode()))
                headers.extend((name, value) for name, value in extra if name not in present)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


def mount_frontend(app: FastAPI, dist_dir: str) -> bool:
    """Serve the built single-page app from dist_dir. Returns False when there is no build.

    Files that exist are served as they are; any other non-API path returns index.html
    so the browser router can show the page. Unknown /api paths stay JSON 404s.
    """
    dist = Path(dist_dir).resolve() if dist_dir else None
    if dist is None or not (dist / "index.html").is_file():
        return False
    index = dist / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / full_path).resolve()
        # Never serve anything outside the build folder.
        if full_path and candidate.is_file() and dist in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, media_type="text/html")

    return True
