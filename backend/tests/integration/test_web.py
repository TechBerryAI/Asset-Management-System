"""Security headers and serving the built frontend in production."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import CONTENT_SECURITY_POLICY, SecurityHeadersMiddleware, mount_frontend


@pytest.mark.integration
def test_api_responses_carry_security_headers(client: TestClient):
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    # JSON is not a page, so it needs no content policy. The app serves plain HTTP only, so no HSTS.
    assert "content-security-policy" not in response.headers
    assert "strict-transport-security" not in response.headers


def _site(tmp_path: Path) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>App</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")
    (tmp_path / "secret.env").write_text("SECRET_KEY=do-not-serve", encoding="utf-8")

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    assert mount_frontend(app, str(dist)) is True
    return TestClient(app)


@pytest.mark.unit
def test_built_frontend_is_served_with_a_content_policy(tmp_path: Path):
    site = _site(tmp_path)

    page = site.get("/")
    assert page.status_code == 200
    assert "<title>App</title>" in page.text
    assert page.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "tiles.openfreemap.org" in page.headers["content-security-policy"]

    script = site.get("/assets/app.js")
    assert script.status_code == 200
    assert "console.log" in script.text


@pytest.mark.unit
def test_browser_routes_open_the_app_but_api_paths_stay_json(tmp_path: Path):
    site = _site(tmp_path)

    assert "<title>App</title>" in site.get("/assets/42/edit").text
    assert site.get("/api/ping").json() == {"ok": True}
    missing = site.get("/api/does-not-exist")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found"}


@pytest.mark.unit
def test_files_outside_the_build_are_never_served(tmp_path: Path):
    site = _site(tmp_path)
    for path in ("/../secret.env", "/..%2Fsecret.env", "/assets/../../secret.env"):
        response = site.get(path)
        assert "do-not-serve" not in response.text


@pytest.mark.unit
def test_missing_build_is_reported_not_served(tmp_path: Path):
    assert mount_frontend(FastAPI(), str(tmp_path / "no-build")) is False
    assert mount_frontend(FastAPI(), "") is False
