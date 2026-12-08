"""API integration tests for report period filters and downloads."""

from __future__ import annotations

from datetime import date
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.models.asset import Asset, AssetType
from app.models.employee import Employee
from app.models.vendor import Vendor


@pytest.mark.integration
def test_complete_assets_period_filters_and_download(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    asset_type_laptop: AssetType,
    vendor_a: Vendor,
):
    today = date.today().isoformat()
    created = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "vendor_id": vendor_a.id,
            "brand": "Lenovo",
            "model": "ThinkPad",
            "serial_number": "SN-REPORT-TODAY",
            "location": "Pune Office",
            "purchase_date": today,
            "purchase_cost": "40000.00",
            "condition": "New",
            "specifications": {
                "ram": "16 GB",
                "ram_type": "DDR5",
                "storage": "512 GB",
                "storage_type": "SSD",
                "generation": "13th Gen",
            },
        },
    )
    assert created.status_code == 201, created.text
    created_code = created.json()["asset_code"]

    all_rows = client.get("/api/reports/complete-assets?period=all", headers=auth_headers)
    assert all_rows.status_code == 200, all_rows.text
    all_rows_data = all_rows.json()
    all_codes = {row["asset_code"] for row in all_rows_data}
    assert available_asset.asset_code in all_codes
    assert created_code in all_codes
    created_row = next(row for row in all_rows_data if row["asset_code"] == created_code)
    assert created_row["location"] == "Pune Office"
    assert created_row["ram"] == "16 GB DDR5"
    assert created_row["ssd"] == "512 GB SSD"
    assert created_row["generation"] == "13th Gen"
    available_row = next(row for row in all_rows_data if row["asset_code"] == available_asset.asset_code)
    assert available_row["location"] == "Mumbai Office"
    assert available_row["ram"] == "16 GB DDR4"
    assert available_row["ssd"] == "512 GB SSD"
    assert available_row["generation"] == "13th Gen"

    daily = client.get("/api/reports/complete-assets?period=daily", headers=auth_headers)
    assert daily.status_code == 200, daily.text
    daily_codes = {row["asset_code"] for row in daily.json()}
    assert created_code in daily_codes
    assert available_asset.asset_code not in daily_codes

    download = client.get(
        "/api/reports/complete-assets?period=daily&format=xlsx",
        headers=auth_headers,
    )
    assert download.status_code == 200, download.text
    assert "spreadsheet" in download.headers["content-type"]
    assert 'filename="complete_assets_daily.xlsx"' in download.headers["content-disposition"]
    workbook = load_workbook(BytesIO(download.content))
    heading_row = [cell.value for cell in workbook.active[1]]
    assert heading_row[0] == "Asset ID"
    assert heading_row[4:7] == ["RAM", "SSD", "Generation"]
    assert heading_row[-2:] == ["Employee", "Location"]
    assert list(created_row).index("location") == list(created_row).index("employee") + 1
    header_rgb = (workbook.active["A1"].font.color.rgb or "").upper()
    assert header_rgb.endswith("1F3F54")


@pytest.mark.integration
def test_employee_and_team_reports_place_location_beside_employee(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    employee_a: Employee,
    employee_c: Employee,
):
    assigned = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "kind": "team",
            "team_department": "Engineering",
            "member_ids": [employee_a.id, employee_c.id],
            "assigned_date": date.today().isoformat(),
        },
    )
    assert assigned.status_code == 201, assigned.text

    by_employee = client.get("/api/reports/employee-assets?period=all", headers=auth_headers)
    assert by_employee.status_code == 200, by_employee.text
    employee_rows = [
        row for row in by_employee.json() if row["asset_code"] == available_asset.asset_code
    ]
    assert employee_rows
    for row in employee_rows:
        keys = list(row)
        assert keys[keys.index("department") + 1] == "location"
        assert row["location"] == "Mumbai"

    employee_download = client.get(
        "/api/reports/employee-assets?period=all&format=xlsx",
        headers=auth_headers,
    )
    assert employee_download.status_code == 200, employee_download.text
    employee_headings = [
        cell.value for cell in load_workbook(BytesIO(employee_download.content)).active[1]
    ]
    assert employee_headings[employee_headings.index("Department") + 1] == "Location"

    by_team = client.get("/api/reports/team-assets?period=all", headers=auth_headers)
    assert by_team.status_code == 200, by_team.text
    team_row = next(row for row in by_team.json() if row["asset_code"] == available_asset.asset_code)
    team_keys = list(team_row)
    assert team_keys[team_keys.index("members") + 1] == "location"
    assert team_row["location"] == "Mumbai"
    assert employee_a.name in team_row["members"]
    assert employee_c.name in team_row["members"]

    team_download = client.get(
        "/api/reports/team-assets?period=all&format=xlsx",
        headers=auth_headers,
    )
    assert team_download.status_code == 200, team_download.text
    team_headings = [cell.value for cell in load_workbook(BytesIO(team_download.content)).active[1]]
    assert team_headings[team_headings.index("Members") + 1] == "Location"


def _locations_for(client: TestClient, auth_headers: dict, path: str, asset_code: str) -> list[str]:
    response = client.get(path, headers=auth_headers)
    assert response.status_code == 200, response.text
    return [row["location"] for row in response.json() if row["asset_code"] == asset_code]


@pytest.mark.integration
def test_report_location_follows_later_updates(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    laptop_asset: Asset,
    employee_a: Employee,
    employee_c: Employee,
):
    assigned = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": available_asset.id,
            "employee_id": employee_a.id,
            "assigned_date": date.today().isoformat(),
        },
    )
    assert assigned.status_code == 201, assigned.text
    team = client.post(
        "/api/assignments",
        headers=auth_headers,
        json={
            "asset_id": laptop_asset.id,
            "kind": "team",
            "team_department": "Engineering",
            "member_ids": [employee_a.id, employee_c.id],
            "assigned_date": date.today().isoformat(),
        },
    )
    assert team.status_code == 201, team.text

    assert _locations_for(
        client, auth_headers, "/api/reports/complete-assets?period=all", available_asset.asset_code
    ) == ["Mumbai"]
    assert set(
        _locations_for(
            client, auth_headers, "/api/reports/employee-assets?period=all", available_asset.asset_code
        )
    ) == {"Mumbai"}
    assert _locations_for(
        client, auth_headers, "/api/reports/team-assets?period=all", laptop_asset.asset_code
    ) == ["Mumbai"]
    assert client.get(f"/api/assets/{available_asset.id}", headers=auth_headers).json()["location"] == "Mumbai"

    kept = client.put(
        f"/api/assets/{available_asset.id}",
        headers=auth_headers,
        json={"location": "Warehouse B"},
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["location"] == "Mumbai"
    assert _locations_for(
        client, auth_headers, "/api/reports/complete-assets?period=all", available_asset.asset_code
    ) == ["Mumbai"]

    moved_employee = client.put(
        f"/api/employees/{employee_a.id}",
        headers=auth_headers,
        json={"location": "Pune HQ"},
    )
    assert moved_employee.status_code == 200, moved_employee.text
    assert _locations_for(
        client, auth_headers, "/api/reports/complete-assets?period=all", available_asset.asset_code
    ) == ["Pune HQ"]
    assert client.get(f"/api/assets/{available_asset.id}", headers=auth_headers).json()["location"] == "Pune HQ"
    assert set(
        _locations_for(
            client, auth_headers, "/api/reports/employee-assets?period=all", laptop_asset.asset_code
        )
    ) == {"Pune HQ", "Mumbai"}
    assert _locations_for(
        client, auth_headers, "/api/reports/team-assets?period=all", laptop_asset.asset_code
    ) == ["Pune HQ, Mumbai"]


@pytest.mark.integration
def test_download_uses_the_type_status_and_search_filters(
    client: TestClient,
    auth_headers: dict,
    available_asset: Asset,
    under_repair_asset: Asset,
    monitor_asset: Asset,
):
    filtered = client.get(
        "/api/reports/complete-assets?period=all&asset_type=CPU&status=AVAILABLE&q=Latitude",
        headers=auth_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert [row["asset_code"] for row in filtered.json()] == [available_asset.asset_code]

    download = client.get(
        "/api/reports/complete-assets?period=all&format=xlsx&asset_type=CPU&status=AVAILABLE",
        headers=auth_headers,
    )
    assert download.status_code == 200, download.text
    sheet = load_workbook(BytesIO(download.content)).active
    codes = [row[0] for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert codes == [available_asset.asset_code]
    assert under_repair_asset.asset_code not in codes
    assert monitor_asset.asset_code not in codes

    pdf = client.get(
        "/api/reports/complete-assets?period=all&format=pdf&asset_type=Monitor&status=AVAILABLE",
        headers=auth_headers,
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    untouched = client.get("/api/reports/complete-assets?period=all", headers=auth_headers)
    assert {available_asset.asset_code, under_repair_asset.asset_code, monitor_asset.asset_code} <= {
        row["asset_code"] for row in untouched.json()
    }


@pytest.mark.integration
def test_invalid_period_is_rejected(client: TestClient, auth_headers: dict):
    response = client.get("/api/reports/repairs?period=yesterday", headers=auth_headers)
    assert response.status_code == 400


@pytest.mark.integration
def test_report_downloads_do_not_run_text_typed_into_the_app(
    client: TestClient, auth_headers: dict, asset_type_laptop: AssetType, db
):
    created = client.post(
        "/api/assets",
        headers=auth_headers,
        json={
            "asset_type_id": asset_type_laptop.id,
            "brand": '=HYPERLINK("http://evil.example","Open")',
            "model": "+cmd",
            "serial_number": "SN-FORMULA-1",
            "condition": "New",
        },
    )
    assert created.status_code == 201, created.text

    csv_text = client.get("/api/reports/complete-assets?period=all&format=csv", headers=auth_headers).text
    assert "'=HYPERLINK" in csv_text
    assert ",=HYPERLINK" not in csv_text and '"=HYPERLINK' not in csv_text

    xlsx = client.get("/api/reports/complete-assets?period=all&format=xlsx", headers=auth_headers)
    ws = load_workbook(BytesIO(xlsx.content)).active
    cells = [cell for row in ws.iter_rows() for cell in row if isinstance(cell.value, str) and "HYPERLINK" in cell.value]
    assert cells and all(cell.data_type == "s" for cell in cells)
