from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from mahe_metering.db.models import Meter, MeterReading, Site
from mahe_metering.qr import scan_url


PASSWORD = "correct horse battery staple"


def login(client, user) -> str:
    response = client.post(
        "/api/v1/auth/token",
        data={"username": user.username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_meter(db_session, electricity_type_id: int) -> tuple[Site, Meter]:
    suffix = uuid4().hex
    site = Site(name=f"Test site {suffix}", code=f"TEST-{suffix}")
    db_session.add(site)
    db_session.flush()
    meter = Meter(site_id=site.id, meter_type_id=electricity_type_id, meter_number=f"EM-{suffix}")
    db_session.add(meter)
    db_session.flush()
    return site, meter


def test_health_endpoints(client):
    assert client.get("/health").json() == {"status": "ok"}
    readiness = client.get("/health/ready")
    assert readiness.status_code == 200
    assert readiness.json() == {"status": "ready", "database": "ok"}


def test_readiness_returns_503_when_database_is_unavailable(client, monkeypatch):
    class UnavailableEngine:
        def connect(self):
            raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr("mahe_metering.api.main.engine", UnavailableEngine())
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "database unavailable"}


def test_jwt_login_and_role_protection(client, actors):
    assert client.get("/api/v1/sites").status_code == 401
    reader_token = login(client, actors["READER"])
    denied = client.post(
        "/api/v1/sites",
        headers=bearer(reader_token),
        json={"name": "Blocked", "code": f"BLOCK-{uuid4().hex}"},
    )
    assert denied.status_code == 403
    admin_token = login(client, actors["ADMIN"])
    created = client.post(
        "/api/v1/sites",
        headers=bearer(admin_token),
        json={"name": "API test site", "code": f"API-{uuid4().hex}"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["name"] == "API test site"
    me = client.get("/api/v1/auth/me", headers=bearer(admin_token))
    assert me.status_code == 200
    assert "ADMIN" in me.json()["roles"]


def test_manual_reading_and_cloud_vision_json(client, actors, db_session, electricity_type_id):
    _, meter = make_meter(db_session, electricity_type_id)
    token = login(client, actors["OPERATOR"])
    created = client.post(
        "/api/v1/readings",
        headers=bearer(token),
        json={
            "meter_id": meter.id,
            "reading_value": "42.125000",
            "reading_unit": "kWh",
            "reading_timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    reading_id = created.json()["id"]
    assert created.json()["captured_by"] == actors["OPERATOR"].id

    vision_response = {"responses": [{"textAnnotations": [{"description": "42.125"}]}]}
    attached = client.put(
        f"/api/v1/readings/{reading_id}/ocr-response",
        headers=bearer(token),
        json=vision_response,
    )
    assert attached.status_code == 200, attached.text
    assert attached.json()["response"] == vision_response
    fetched = client.get(f"/api/v1/readings/{reading_id}/ocr-response", headers=bearer(token))
    assert fetched.status_code == 200
    assert fetched.json()["response"] == vision_response


def test_csv_import_is_atomic_and_uses_authenticated_user(client, actors, db_session, electricity_type_id):
    site, meter = make_meter(db_session, electricity_type_id)
    token = login(client, actors["OPERATOR"])
    timestamp = datetime.now(timezone.utc).isoformat()
    timestamp2 = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    csv_content = (
        "site_code,meter_number,reading_value,reading_unit,reading_timestamp\n"
        f"{site.code},{meter.meter_number},12.5,kWh,{timestamp}\n"
        f"{site.code},{meter.meter_number},13.5,kWh,{timestamp2}\n"
    )
    imported = client.post(
        "/api/v1/readings/import/csv",
        headers=bearer(token),
        files={"file": ("readings.csv", csv_content, "text/csv")},
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["imported"] == 2
    reading_id = imported.json()["reading_ids"][0]
    assert client.get(f"/api/v1/readings/{reading_id}", headers=bearer(token)).json()["captured_by"] == actors["OPERATOR"].id

    before = db_session.scalar(select(func.count()).select_from(MeterReading))
    invalid_csv = (
        "site_code,meter_number,reading_value,reading_unit,reading_timestamp\n"
        f"{site.code},{meter.meter_number},15,kWh,{datetime.now(timezone.utc).isoformat()}\n"
        f"UNKNOWN,{meter.meter_number},16,kWh,{datetime.now(timezone.utc).isoformat()}\n"
    )
    rejected = client.post(
        "/api/v1/readings/import/csv",
        headers=bearer(token),
        files={"file": ("bad.csv", invalid_csv, "text/csv")},
    )
    assert rejected.status_code == 422
    after = db_session.scalar(select(func.count()).select_from(MeterReading))
    assert after == before


def test_login_rate_limit_returns_retry_after(client, actors):
    for _ in range(8):
        response = client.post(
            "/api/v1/auth/token",
            data={"username": actors["READER"].username, "password": "incorrect"},
        )
        assert response.status_code == 401
    limited = client.post(
        "/api/v1/auth/token",
        data={"username": actors["READER"].username, "password": "incorrect"},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0

def test_meter_lookup_by_qr_token(client, actors, db_session, electricity_type_id):
    site, meter = make_meter(db_session, electricity_type_id)
    token = login(client, actors["READER"])
    url = f"/api/v1/meters/by-qr/{meter.qr_token}"

    found = client.get(url, headers=bearer(token))
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["id"] == meter.id
    assert body["site_name"] == site.name
    assert body["meter_type_name"] == "ELECTRICITY"
    assert body["last_reading_value"] is None

    db_session.add(
        MeterReading(
            meter_id=meter.id,
            captured_by=actors["OPERATOR"].id,
            reading_value=Decimal("120.5"),
            reading_unit="kWh",
            reading_timestamp=datetime.now(timezone.utc),
        )
    )
    db_session.flush()
    again = client.get(url, headers=bearer(token)).json()
    assert Decimal(again["last_reading_value"]) == Decimal("120.5")
    assert again["last_reading_unit"] == "kWh"

    assert client.get(url).status_code == 401
    assert client.get(f"/api/v1/meters/by-qr/{uuid4()}", headers=bearer(token)).status_code == 404


def test_every_meter_gets_its_own_token(db_session, electricity_type_id):
    _, first = make_meter(db_session, electricity_type_id)
    _, second = make_meter(db_session, electricity_type_id)
    assert first.qr_token != second.qr_token


def test_scan_url_uses_public_app_url(monkeypatch):
    monkeypatch.setenv("PUBLIC_APP_URL", "https://meters.example.test/")
    token = uuid4()
    assert scan_url(token) == f"https://meters.example.test/m/{token}"


def test_meter_qr_png_is_admin_only(client, actors, db_session, electricity_type_id):
    _, meter = make_meter(db_session, electricity_type_id)
    url = f"/api/v1/meters/{meter.id}/qr.png"
    operator = login(client, actors["OPERATOR"])
    assert client.get(url, headers=bearer(operator)).status_code == 403

    admin = login(client, actors["ADMIN"])
    ok = client.get(url, headers=bearer(admin))
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "image/png"
    assert ok.content.startswith(b"\x89PNG")
    assert client.get("/api/v1/meters/999999999/qr.png", headers=bearer(admin)).status_code == 404