"""招聘会现场签到：登录后记账，不授予本场成员，不返回简历或 token。"""
from __future__ import annotations

import os
import sqlite3


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _grant_core(client, headers: dict) -> None:
    resp = client.post(
        "/v1/compliance/consent/grant",
        headers=headers,
        json={"scope": "jobseeker_core"},
    )
    assert resp.status_code == 200, resp.get_json()


def _open_event(client, organizer_headers: dict, name: str = "签到招聘会") -> str:
    resp = client.post("/v1/jobfair/events", headers=organizer_headers, json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["event"]["id"]


def _member_role(user_id: str, event_id: str) -> str | None:
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT role FROM jobfair_event_members WHERE event_id = ? AND user_id = ?",
        (event_id, user_id),
    ).fetchone()
    conn.close()
    return row["role"] if row else None


def _checkin_row(checkin_id: str):
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT id, user_id, event_id, intent FROM jobfair_checkins WHERE id = ?",
        (checkin_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def test_checkin_requires_login(client):
    resp = client.post("/v1/jobfair/check-in", json={"event_id": "some-event"})
    assert resp.status_code == 401


def test_checkin_requires_consent(client):
    _, org_headers = _register(client, "checkin-org-consent@test.com")
    event_id = _open_event(client, org_headers)
    _, headers = _register(client, "checkin-noconsent@test.com")
    resp = client.post(
        "/v1/jobfair/check-in",
        headers=headers,
        json={"event_id": event_id, "intent": "后端开发"},
    )
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "consent_required"


def test_checkin_requires_event_id(client):
    _, headers = _register(client, "checkin-noevent@test.com")
    _grant_core(client, headers)
    resp = client.post("/v1/jobfair/check-in", headers=headers, json={"intent": "后端开发"})
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "bad_request"


def test_checkin_unknown_event_404(client):
    _, headers = _register(client, "checkin-unknown@test.com")
    _grant_core(client, headers)
    resp = client.post(
        "/v1/jobfair/check-in",
        headers=headers,
        json={"event_id": "no-such-event"},
    )
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"


def test_checkin_persists_without_granting_membership(client):
    _, org_headers = _register(client, "checkin-org@test.com")
    event_id = _open_event(client, org_headers, "南粤签到场")
    seeker_id, seeker_headers = _register(client, "checkin-seeker@test.com")
    _grant_core(client, seeker_headers)

    resp = client.post(
        "/v1/jobfair/check-in",
        headers=seeker_headers,
        json={"event_id": event_id, "intent": "  前端开发  "},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["checked_in"] is True
    assert body["user_id"] == seeker_id
    assert body["event_id"] == event_id
    assert body["intent"] == "前端开发"
    assert body["checkin_id"]
    assert "access_token" not in body
    assert "token" not in body
    assert "resume" not in body
    assert "resume_text" not in body
    assert "matches" not in body

    row = _checkin_row(body["checkin_id"])
    assert row == {
        "id": body["checkin_id"],
        "user_id": seeker_id,
        "event_id": event_id,
        "intent": "前端开发",
    }
    assert _member_role(seeker_id, event_id) is None

    listed = client.get("/v1/jobfair/events", headers=seeker_headers)
    assert listed.status_code == 200, listed.get_json()
    ids = [item["id"] for item in listed.get_json().get("events", [])]
    assert event_id not in ids
