"""招聘会开关与按场角色：默认不进入主产品路径，证件号只给本场主办方。"""
from __future__ import annotations

import os
import tempfile

from src.app import create_app


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_disabled_jobfair_leaves_product_routes(monkeypatch):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    monkeypatch.setenv("DATABASE_PATH", path)
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    monkeypatch.setenv("WECHAT_DEV_MODE", "true")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "skip")
    monkeypatch.setenv("PAYMENT_STUB_MODE", "true")
    monkeypatch.setenv("THOMAS_CORE_MODE", "inprocess")
    monkeypatch.setenv("JOBFAIR_ENABLED", "false")
    application = create_app("testing")
    client = application.test_client()

    assert client.post("/v1/auth/sms/send-code", json={"phone": "13800001111"}).status_code == 404
    assert client.get("/v1/companies").status_code == 404
    assert client.post("/v1/jobfair/events", json={"name": "南粤"}).status_code == 404
    assert client.get("/v1/jobfair/events").status_code == 404
    assert client.post("/v1/jobfair/check-in", json={"event_id": "x"}).status_code == 404

    listed = client.get("/v1/jobs/list")
    assert listed.status_code == 200
    body = listed.get_json()
    assert "counts" not in body
    assert body["jobs"]
    assert "attendance" not in body["jobs"][0]
    os.unlink(path)


def test_organizer_roster_is_the_only_id_number_list(client):
    organizer_id, organizer_headers = _register(client, "fair-organizer@test.com")
    seeker_id, seeker_headers = _register(client, "fair-seeker@test.com")
    grant = client.post(
        "/v1/compliance/consent/grant",
        headers=seeker_headers,
        json={"scope": "jobseeker_core"},
    )
    assert grant.status_code == 200, grant.get_json()

    created = client.post("/v1/jobfair/events", headers=organizer_headers, json={"name": "南粤一场"})
    assert created.status_code == 201, created.get_json()
    event_id = created.get_json()["event"]["id"]
    assert created.get_json()["event"]["role"] == "organizer"

    sessions = client.get("/v1/appointments/sessions", headers=seeker_headers)
    assert sessions.status_code == 200, sessions.get_json()
    session_id = sessions.get_json()["sessions"][0]["id"]

    attached = client.post(
        f"/v1/jobfair/events/{event_id}/sessions/{session_id}",
        headers=organizer_headers,
    )
    assert attached.status_code == 200, attached.get_json()

    booked = client.post(
        "/v1/appointments",
        headers=seeker_headers,
        json={
            "role": "candidate",
            "phone": "13800002222",
            "name": "求职者",
            "id_type": "id_card",
            "id_number": "440301199001011234",
            "session_id": session_id,
        },
    )
    assert booked.status_code == 201, booked.get_json()

    denied = client.get(f"/v1/jobfair/events/{event_id}/appointments", headers=seeker_headers)
    assert denied.status_code == 403

    # 求职者看不到别人的名册；自己的 /mine 仍只含自己的记录。
    mine = client.get("/v1/appointments/mine", headers=seeker_headers)
    assert mine.status_code == 200
    own = mine.get_json()["appointments"]
    assert len(own) == 1
    assert own[0]["id_number"] == "440301199001011234"

    roster = client.get(f"/v1/jobfair/events/{event_id}/appointments", headers=organizer_headers)
    assert roster.status_code == 200, roster.get_json()
    rows = roster.get_json()["appointments"]
    assert len(rows) == 1
    assert rows[0]["id_number"] == "440301199001011234"
    assert rows[0]["user_id"] != organizer_id

    granted = client.post(
        f"/v1/jobfair/events/{event_id}/members",
        headers=organizer_headers,
        json={"user_id": seeker_id, "role": "jobseeker"},
    )
    assert granted.status_code == 200, granted.get_json()
    assert granted.get_json()["role"] == "jobseeker"

    still_denied = client.get(
        f"/v1/jobfair/events/{event_id}/appointments", headers=seeker_headers
    )
    assert still_denied.status_code == 403


def test_organizer_can_list_and_close_an_event(client):
    _organizer_id, organizer_headers = _register(client, "fair-closer@test.com")
    _seeker_id, seeker_headers = _register(client, "fair-outsider@test.com")

    created = client.post(
        "/v1/jobfair/events",
        headers=organizer_headers,
        json={"name": "可关闭的一场", "starts_at": "2026-12-01", "ends_at": "2026-12-31"},
    )
    assert created.status_code == 201, created.get_json()
    event_id = created.get_json()["event"]["id"]

    listed = client.get("/v1/jobfair/events", headers=organizer_headers)
    assert listed.status_code == 200, listed.get_json()
    names = [row["name"] for row in listed.get_json()["events"]]
    assert "可关闭的一场" in names

    hidden = client.get("/v1/jobfair/events", headers=seeker_headers)
    assert hidden.status_code == 200
    assert all(row["id"] != event_id for row in hidden.get_json()["events"])

    denied = client.post(f"/v1/jobfair/events/{event_id}/close", headers=seeker_headers)
    assert denied.status_code == 403

    closed = client.post(f"/v1/jobfair/events/{event_id}/close", headers=organizer_headers)
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()["status"] == "closed"

    detail = client.get(f"/v1/jobfair/events/{event_id}", headers=organizer_headers)
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["event"]["status"] == "closed"
    assert "appointments" not in detail.get_json()["event"]

    opened = client.post(f"/v1/jobfair/events/{event_id}/open", headers=organizer_headers)
    assert opened.status_code == 200
    assert opened.get_json()["status"] == "open"
