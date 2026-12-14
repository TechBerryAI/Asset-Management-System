"""Same-origin map tile proxy for Agent Tracking.

Browsers must not load tiles from tile.openstreetmap.org — OSM returns 403
"Access blocked" images for typical app usage. The SPA requests
``/api/map/tiles/{z}/{x}/{y}.png`` and this router fetches Carto Voyager
(OSM-derived) tiles server-side.
"""

from __future__ import annotations

import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import Response

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/map", tags=["map"])

_UPSTREAM = (
    "https://a.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
    "https://b.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
    "https://c.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
)
_UA = "AssetManagementSystem/1.0 (agent-tracking map; +https://localhost)"
_TIMEOUT_SEC = 12


@router.get("/tiles/{z}/{x}/{y}.png", response_class=Response)
def proxy_street_tile(
    z: int = Path(..., ge=0, le=22),
    x: int = Path(..., ge=0),
    y: int = Path(..., ge=0),
):
    """Proxy one street basemap PNG. Public GET — tiles contain no private data."""
    max_index = (1 << z) - 1
    if x > max_index or y > max_index:
        raise HTTPException(status_code=400, detail="Tile coordinates out of range for zoom.")

    last_error: Exception | None = None
    for template in _UPSTREAM:
        url = template.format(z=z, x=x, y=y)
        try:
            req = Request(url, headers={"User-Agent": _UA, "Accept": "image/png,*/*"})
            with urlopen(req, timeout=_TIMEOUT_SEC) as resp:  # noqa: S310 — fixed HTTPS hosts only
                data = resp.read()
                content_type = resp.headers.get("Content-Type", "image/png")
            if not data:
                continue
            return Response(
                content=data,
                media_type=content_type.split(";")[0].strip() or "image/png",
                headers={
                    "Cache-Control": "public, max-age=86400",
                },
            )
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = exc
            logger.warning("Map tile upstream failed (%s): %s", url, exc)
            continue

    logger.error("All map tile upstreams failed for z=%s x=%s y=%s: %s", z, x, y, last_error)
    raise HTTPException(status_code=502, detail="Map tile upstream unavailable.")
