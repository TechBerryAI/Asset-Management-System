"""Map tile proxy rejects out-of-range coordinates."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_tile_rejects_out_of_range_xy(client: TestClient):
    # z=1 allows only x,y in 0..1
    response = client.get("/api/map/tiles/1/5/0.png")
    assert response.status_code == 400
