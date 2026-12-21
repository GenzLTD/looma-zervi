"""招聘会访客轻量签到（NTAG 短 ID）与绑定升级契约测试。

访客 = 未预约、无账号的到场者（典型是求职者亲属）。身份载体是 ai-passport
NTAG 短 ID，不另造临时码。签到无鉴权、只记账；绑定升级需登录，把访客记录
认领到账号，保留身份轨迹。
"""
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


def _open_event(client, organizer_headers: dict, name: str = "访客签到场") -> str:
    resp = client.post("/v1/jobfair/events", headers=organizer_headers, json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["event"]["id"]


def _row(checkin_id: str):
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM jobfair_checkins WHERE id = ?", (checkin_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def _rows_by_short_id(short_id: str):
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM jobfair_checkins WHERE short_id = ?", (short_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _member_role(user_id: str, event_id: str):
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    row = conn.execute(
        "SELECT role FROM jobfair_event_members WHERE event_id = ? AND user_id = ?",
        (event_id, user_id),
    ).fetchone()
    conn.close()
    return row[0] if row else None


def test_visitor_checkin_requires_no_auth(client):
    _, org = _register(client, "v-org@test.com")
    event_id = _open_event(client, org)
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": event_id, "short_id": "a1b2", "visitor_relation": "亲属"},
    )
    assert resp.status_code == 200, resp.get_json()


def test_visitor_checkin_persists_identity(client):
    _, org = _register(client, "v-org2@test.com")
    event_id = _open_event(client, org)
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={
            "event_id": event_id,
            "short_id": "beef",
            "intent": "陪同求职",
            "visitor_relation": "亲属",
        },
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["checked_in"] is True
    assert body["identity_type"] == "visitor"
    assert body["user_id"] is None
    assert body["short_id"] == "beef"
    assert body["visitor_relation"] == "亲属"
    assert body["event_id"] == event_id
    assert body["intent"] == "陪同求职"
    for forbidden in ("access_token", "token", "resume", "resume_text", "matches"):
        assert forbidden not in body

    row = _row(body["checkin_id"])
    assert row["user_id"] is None
    assert row["identity_type"] == "visitor"
    assert row["short_id"] == "beef"
    assert row["visitor_relation"] == "亲属"
    assert row["event_id"] == event_id


def test_visitor_checkin_does_not_grant_membership(client):
    _, org = _register(client, "v-org3@test.com")
    event_id = _open_event(client, org)
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": event_id, "short_id": "c3d4"},
    )
    assert resp.status_code == 200, resp.get_json()
    checkin_id = resp.get_json()["checkin_id"]
    assert _row(checkin_id)["identity_type"] == "visitor"
    # 访客签到不产生任何本场成员记录（user_id 为 NULL，无从授予）
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    n = conn.execute(
        "SELECT COUNT(*) FROM jobfair_event_members WHERE event_id = ?", (event_id,)
    ).fetchone()[0]
    conn.close()
    assert n == 1  # 只有 organizer 本人


def test_visitor_checkin_requires_event_and_short_id(client):
    resp = client.post("/v1/jobfair/check-in/visitor", json={"short_id": "a1b2"})
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "bad_request"
    resp = client.post("/v1/jobfair/check-in/visitor", json={"event_id": "x"})
    assert resp.status_code == 400


def test_visitor_checkin_rejects_bad_short_id(client):
    _, org = _register(client, "v-org4@test.com")
    event_id = _open_event(client, org)
    for bad in ("ab", "a b", "tok.en", "-abc", "Bearer.xyz"):
        resp = client.post(
            "/v1/jobfair/check-in/visitor",
            json={"event_id": event_id, "short_id": bad},
        )
        assert resp.status_code == 400, f"short_id={bad!r} -> {resp.get_json()}"


def test_visitor_checkin_unknown_event_404(client):
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": "no-such-event", "short_id": "a1b2"},
    )
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"


def test_visitor_checkin_closed_event_403(client):
    _, org = _register(client, "v-org5@test.com")
    event_id = _open_event(client, org)
    resp = client.post(f"/v1/jobfair/events/{event_id}/close", headers=org)
    assert resp.status_code == 200, resp.get_json()
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": event_id, "short_id": "a1b2"},
    )
    assert resp.status_code == 403


def test_bind_requires_auth(client):
    resp = client.post(
        "/v1/jobfair/passport/bind",
        json={"event_id": "x", "short_id": "a1b2"},
    )
    assert resp.status_code == 401


def test_bind_claims_visitor_checkin(client):
    _, org = _register(client, "v-org6@test.com")
    event_id = _open_event(client, org)
    check = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": event_id, "short_id": "d4e5", "visitor_relation": "朋友"},
    )
    assert check.status_code == 200, check.get_json()
    checkin_id = check.get_json()["checkin_id"]

    seeker_id, headers = _register(client, "v-seeker@test.com")
    resp = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers,
        json={"event_id": event_id, "short_id": "d4e5"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["bound"] is True
    assert body["updated"] == 1
    assert body["user_id"] == seeker_id

    # 轨迹保留：identity_type 仍为 visitor，short_id/relation 未丢，user_id 回填
    row = _row(checkin_id)
    assert row["identity_type"] == "visitor"
    assert row["short_id"] == "d4e5"
    assert row["visitor_relation"] == "朋友"
    assert row["user_id"] == seeker_id
    # 绑定不授予本场成员
    assert _member_role(seeker_id, event_id) is None


def test_bind_is_idempotent_and_scoped(client):
    _, org = _register(client, "v-org7@test.com")
    e1 = _open_event(client, org, "绑定场一")
    e2 = _open_event(client, org, "绑定场二")
    client.post(
        "/v1/jobfair/check-in/visitor", json={"event_id": e1, "short_id": "f6a7"}
    )
    client.post(
        "/v1/jobfair/check-in/visitor", json={"event_id": e2, "short_id": "f6a7"}
    )
    seeker_id, headers = _register(client, "v-seeker2@test.com")

    # 只认领 e1 那条
    r1 = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": e1, "short_id": "f6a7"},
    )
    assert r1.status_code == 200 and r1.get_json()["updated"] == 1

    # 二次绑定同一条 → 无可认领，404（不覆盖、不重复）
    r2 = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": e1, "short_id": "f6a7"},
    )
    assert r2.status_code == 404
    assert r2.get_json()["error"] == "not_found"

    # e2 那条仍未被认领
    rows = _rows_by_short_id("f6a7")
    assert len(rows) == 2
    by_event = {r["event_id"]: r for r in rows}
    assert by_event[e1]["user_id"] == seeker_id
    assert by_event[e2]["user_id"] is None


def test_bind_unknown_short_id_404(client):
    _, org = _register(client, "v-org8@test.com")
    event_id = _open_event(client, org)
    _, headers = _register(client, "v-seeker3@test.com")
    resp = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": event_id, "short_id": "ffff"},
    )
    assert resp.status_code == 404
