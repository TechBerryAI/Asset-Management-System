"""Admin and USB access: Admins can see the approved list and the proof; other users cannot."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.users import _login_headers

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture(autouse=True)
def _no_bundled_proof(monkeypatch):
    monkeypatch.setattr("app.services.admin_access.default_proof_paths", lambda: [])


def _upload(client: TestClient, headers: dict, name: str = "approval.png", data: bytes = PNG):
    return client.post(
        "/api/admin-access",
        headers=headers,
        files={"file": (name, io.BytesIO(data), "image/png")},
    )


@pytest.mark.integration
def test_signed_out_user_cannot_read_admin_access(client: TestClient):
    assert client.get("/api/admin-access").status_code == 401
    assert client.get("/api/admin-access/file").status_code == 401


@pytest.mark.integration
def test_user_cannot_read_or_upload_admin_access(client: TestClient, user_with_permissions):
    user = user_with_permissions()
    headers = _login_headers(client, user.email, "UserPass123!")
    assert client.get("/api/admin-access", headers=headers).status_code == 403
    assert client.get("/api/admin-access/file", headers=headers).status_code == 403
    assert _upload(client, headers).status_code == 403


@pytest.mark.integration
def test_admin_sees_the_approved_admin_and_usb_users(client: TestClient, auth_headers: dict):
    info = client.get("/api/admin-access", headers=auth_headers)
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["status"] == "Approved"
    assert body["access_type"] == "Admin & USB access"
    assert body["duration"] == "6 months"
    assert body["approved_by"] == "Unmesh Tari"
    assert body["next_review"] == "2027-06-20"
    assert [person["name"] for person in body["users"]] == [
        "Rahul Roshan",
        "Chetan Gore",
        "Manohar Naik",
        "Nikhil Raut",
        "Raj Kadam",
        "Kunal Kolambkar",
        "Suyoug Yadav",
        "Ganesh Gupta",
        "Ankur Rahate",
    ]
    assert body["proof"]["available"] is False
    missing = client.get("/api/admin-access/file", headers=auth_headers)
    assert missing.status_code == 404


@pytest.mark.integration
def test_admin_uploads_and_can_view_or_download_the_proof(client: TestClient, auth_headers: dict):
    uploaded = _upload(client, auth_headers, "Admin-USB-Approval.png")
    assert uploaded.status_code == 201, uploaded.text
    body = uploaded.json()
    assert body["proof"]["available"] is True
    assert body["proof"]["file_name"] == "Admin-USB-Approval.png"
    assert body["can_upload"] is True

    viewed = client.get("/api/admin-access/file", headers=auth_headers)
    assert viewed.status_code == 200
    assert viewed.headers["content-type"].startswith("image/png")
    assert "inline" in viewed.headers["content-disposition"]
    assert viewed.content.startswith(b"\x89PNG")

    downloaded = client.get("/api/admin-access/file?download=true", headers=auth_headers)
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert "Admin-USB-Approval.png" in downloaded.headers["content-disposition"]


@pytest.mark.integration
def test_admin_replace_keeps_only_the_new_proof(client: TestClient, auth_headers: dict):
    first = _upload(client, auth_headers, "old.png")
    assert first.status_code == 201, first.text
    replacement = b"%PDF-1.4\n% new approval\n"
    second = client.post(
        "/api/admin-access",
        headers=auth_headers,
        files={"file": ("new.pdf", io.BytesIO(replacement), "application/pdf")},
    )
    assert second.status_code == 201, second.text
    assert second.json()["proof"]["file_name"] == "new.pdf"
    viewed = client.get("/api/admin-access/file", headers=auth_headers)
    assert viewed.content == replacement
    assert viewed.headers["content-type"].startswith("application/pdf")


@pytest.mark.integration
def test_admin_access_proof_must_be_a_pdf_or_image(client: TestClient, auth_headers: dict):
    refused = _upload(client, auth_headers, "notes.txt", b"not a proof")
    assert refused.status_code == 400
    assert "PDF" in refused.json()["detail"]
