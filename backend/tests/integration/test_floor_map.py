"""Floor map PDF: view and download for signed-in users, upload for Admins only."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.users import _login_headers

PDF = b"%PDF-1.4\n% floor map\n"


@pytest.fixture(autouse=True)
def _no_bundled_map(monkeypatch):
    monkeypatch.setattr("app.services.floor_map.default_map_paths", lambda: [])
    monkeypatch.setattr("app.services.floor_map.default_server_room_paths", lambda: [])


def _upload(client: TestClient, headers: dict, name: str = "floor-map.pdf", data: bytes = PDF):
    return client.post(
        "/api/floor-map",
        headers=headers,
        files={"file": (name, io.BytesIO(data), "application/pdf")},
    )


@pytest.mark.integration
def test_signed_out_user_cannot_read_the_floor_map(client: TestClient):
    assert client.get("/api/floor-map").status_code == 401
    assert client.get("/api/floor-map/file").status_code == 401


@pytest.mark.integration
def test_user_sees_empty_floor_map_until_admin_uploads(client: TestClient, user_with_permissions):
    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    empty = client.get("/api/floor-map", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["available"] is False
    assert empty.json()["can_upload"] is False
    missing = client.get("/api/floor-map/file", headers=headers)
    assert missing.status_code == 404


@pytest.mark.integration
def test_user_cannot_upload_the_floor_map(client: TestClient, user_with_permissions):
    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    refused = _upload(client, headers)
    assert refused.status_code == 403


@pytest.mark.integration
def test_admin_uploads_and_user_can_view_or_download_floor_map(
    client: TestClient, auth_headers: dict, user_with_permissions
):
    uploaded = _upload(client, auth_headers, "Office-Floor.pdf")
    assert uploaded.status_code == 201, uploaded.text
    body = uploaded.json()
    assert body["available"] is True
    assert body["file_name"] == "Office-Floor.pdf"
    assert body["can_upload"] is True

    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    info = client.get("/api/floor-map", headers=headers)
    assert info.status_code == 200
    assert info.json()["available"] is True
    assert info.json()["can_upload"] is False

    viewed = client.get("/api/floor-map/file", headers=headers)
    assert viewed.status_code == 200
    assert viewed.headers["content-type"].startswith("application/pdf")
    assert "inline" in viewed.headers["content-disposition"]
    assert viewed.content.startswith(b"%PDF-")

    downloaded = client.get("/api/floor-map/file?download=true", headers=headers)
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert "Office-Floor.pdf" in downloaded.headers["content-disposition"]


@pytest.mark.integration
def test_admin_replace_keeps_only_the_new_floor_map(client: TestClient, auth_headers: dict):
    first = _upload(client, auth_headers, "old.pdf")
    assert first.status_code == 201, first.text
    second = _upload(client, auth_headers, "new.pdf", b"%PDF-1.4\n% replacement map\n")
    assert second.status_code == 201, second.text
    assert second.json()["file_name"] == "new.pdf"
    viewed = client.get("/api/floor-map/file", headers=auth_headers)
    assert viewed.content == b"%PDF-1.4\n% replacement map\n"


@pytest.mark.integration
def test_floor_map_must_be_a_pdf(client: TestClient, auth_headers: dict):
    refused = _upload(client, auth_headers, "notes.txt", b"not a pdf")
    assert refused.status_code == 400
    assert "PDF" in refused.json()["detail"]


def _upload_server_room(client: TestClient, headers: dict, name: str = "server-room.pdf", data: bytes = PDF):
    return client.post(
        "/api/floor-map/server-room",
        headers=headers,
        files={"file": (name, io.BytesIO(data), "application/pdf")},
    )


@pytest.mark.integration
def test_user_can_view_and_download_server_room_pdf(
    client: TestClient, auth_headers: dict, user_with_permissions
):
    uploaded = _upload_server_room(client, auth_headers, "Server-Room.pdf", b"%PDF-1.3\n% server room\n")
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["file_name"] == "Server-Room.pdf"

    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    viewed = client.get("/api/floor-map/server-room/file", headers=headers)
    assert viewed.status_code == 200
    assert "inline" in viewed.headers["content-disposition"]
    assert viewed.content.startswith(b"%PDF-")

    downloaded = client.get("/api/floor-map/server-room/file?download=true", headers=headers)
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert "Server-Room.pdf" in downloaded.headers["content-disposition"]

    # The office floor map stays a separate file in the same Settings section.
    floor = _upload(client, auth_headers, "Office-Floor.pdf")
    assert floor.status_code == 201, floor.text
    assert client.get("/api/floor-map/file", headers=headers).content.startswith(b"%PDF-")
    assert client.get("/api/floor-map/server-room/file", headers=headers).content == b"%PDF-1.3\n% server room\n"


@pytest.mark.integration
def test_user_cannot_upload_the_server_room_pdf(client: TestClient, user_with_permissions):
    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    refused = _upload_server_room(client, headers)
    assert refused.status_code == 403
