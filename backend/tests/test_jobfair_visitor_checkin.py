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
    assert body["idempotent"] is False
    assert body["bind_status"] == "active"
    assert body["user_id"] == seeker_id
    assert body["session_id"]  # 绑定会话 UUID

    # 轨迹保留：identity_type 仍为 visitor，short_id/relation 未丢，user_id 回填
    row = _row(checkin_id)
    assert row["identity_type"] == "visitor"
    assert row["short_id"] == "d4e5"
    assert row["visitor_relation"] == "朋友"
    assert row["user_id"] == seeker_id
    assert row["bind_status"] == "active"
    assert row["bind_session_id"] == body["session_id"]
    assert row["bound_at"]
    assert row["revoked_at"] is None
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
    assert r1.status_code == 200 and r1.get_json()["idempotent"] is False
    session1 = r1.get_json()["session_id"]

    # 同一用户重复绑定 → 幂等，不新发会话、不让自己的会话失效
    r2 = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": e1, "short_id": "f6a7"},
    )
    assert r2.status_code == 200
    assert r2.get_json()["idempotent"] is True
    assert r2.get_json()["session_id"] == session1

    # e2 那条仍未被认领（绑定按 event_id 隔离）
    rows = _rows_by_short_id("f6a7")
    assert len(rows) == 2
    by_event = {r["event_id"]: r for r in rows}
    assert by_event[e1]["user_id"] == seeker_id
    assert by_event[e1]["bind_status"] == "active"
    assert by_event[e2]["user_id"] is None
    assert by_event[e2]["bind_status"] is None


def test_bind_unknown_short_id_404(client):
    _, org = _register(client, "v-org8@test.com")
    event_id = _open_event(client, org)
    _, headers = _register(client, "v-seeker3@test.com")
    resp = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": event_id, "short_id": "ffff"},
    )
    assert resp.status_code == 404


def _active_rows(short_id: str):
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT * FROM jobfair_checkins
            WHERE short_id = ? AND bind_status = 'active'""", (short_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── 授权桥第一层：一次性绑定 / 旧会话失效 / 撤销 ──

def test_rule1_bind_rejects_bad_short_id(client):
    """绑定与签到共用短 ID 格式门禁，避免把 URL/token 塞进标识字段。"""
    _, org = _register(client, "v-org9@test.com")
    event_id = _open_event(client, org)
    _, headers = _register(client, "v-seeker4@test.com")
    resp = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": event_id, "short_id": "Bearer.xyz"},
    )
    assert resp.status_code == 400


def test_rule2_rebind_by_another_user_supersedes_old_session(client):
    """换人重绑：旧会话 superseded、新会话 active，同一短 ID 只有一个 active。"""
    _, org = _register(client, "v-org10@test.com")
    event_id = _open_event(client, org)
    check = client.post(
        "/v1/jobfair/check-in/visitor", json={"event_id": event_id, "short_id": "b1c2"}
    )
    assert check.status_code == 200, check.get_json()
    old_checkin_id = check.get_json()["checkin_id"]

    _, h1 = _register(client, "v-holder1@test.com")
    r1 = client.post("/v1/jobfair/passport/bind", headers=h1,
                     json={"event_id": event_id, "short_id": "b1c2"})
    assert r1.status_code == 200, r1.get_json()
    session1 = r1.get_json()["session_id"]
    assert r1.get_json()["superseded"] is False

    _, h2 = _register(client, "v-holder2@test.com")
    r2 = client.post("/v1/jobfair/passport/bind", headers=h2,
                     json={"event_id": event_id, "short_id": "b1c2"})
    assert r2.status_code == 200, r2.get_json()
    body2 = r2.get_json()
    assert body2["superseded"] is True
    assert body2["session_id"] != session1  # 新会话

    # 旧行失效、轨迹保留；新行 active
    old = _row(old_checkin_id)
    assert old["bind_status"] == "superseded"
    assert old["bind_session_id"] == session1
    assert old["user_id"]  # 原持有人仍是旧用户，轨迹不覆盖
    assert old["revoked_at"]
    new = _active_rows("b1c2")
    assert len(new) == 1, "一次性绑定：同一短 ID 只允许一个 active"
    assert new[0]["bind_session_id"] == body2["session_id"]


def test_rule3_revoke_marks_session_revoked(client):
    """本人撤销：active → revoked，重复撤销幂等，不误伤他人会话。"""
    _, org = _register(client, "v-org11@test.com")
    event_id = _open_event(client, org)
    client.post("/v1/jobfair/check-in/visitor",
                json={"event_id": event_id, "short_id": "c1d2"})
    _, h1 = _register(client, "v-revoker@test.com")
    bound = client.post("/v1/jobfair/passport/bind", headers=h1,
                        json={"event_id": event_id, "short_id": "c1d2"})
    assert bound.status_code == 200, bound.get_json()
    session = bound.get_json()["session_id"]

    rv = client.post("/v1/jobfair/passport/revoke", headers=h1,
                     json={"event_id": event_id, "short_id": "c1d2"})
    assert rv.status_code == 200, rv.get_json()
    assert rv.get_json()["revoked_count"] == 1
    row = _active_rows("c1d2")
    assert row == [], "撤销后无 active 会话"

    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    r = conn.execute("SELECT bind_status, revoked_at FROM jobfair_checkins "
                     "WHERE bind_session_id = ?", (session,)).fetchone()
    conn.close()
    assert r["bind_status"] == "revoked"
    assert r["revoked_at"]

    # 幂等：再撤销一次，revoked_count=0，不报错
    rv2 = client.post("/v1/jobfair/passport/revoke", headers=h1,
                      json={"event_id": event_id, "short_id": "c1d2"})
    assert rv2.status_code == 200 and rv2.get_json()["revoked_count"] == 0


def test_rule3_revoke_requires_auth_and_event(client):
    resp = client.post("/v1/jobfair/passport/revoke", json={"event_id": "x"})
    assert resp.status_code == 401
    _, h = _register(client, "v-revoker2@test.com")
    resp = client.post("/v1/jobfair/passport/revoke", headers=h, json={})
    assert resp.status_code == 400


def test_rule3_revoke_only_own_session(client):
    """无法撤销他人的绑定会话。"""
    _, org = _register(client, "v-org12@test.com")
    event_id = _open_event(client, org)
    client.post("/v1/jobfair/check-in/visitor",
                json={"event_id": event_id, "short_id": "d1e2"})
    _, h1 = _register(client, "v-owner@test.com")
    client.post("/v1/jobfair/passport/bind", headers=h1,
                json={"event_id": event_id, "short_id": "d1e2"})
    _, h2 = _register(client, "v-other@test.com")
    rv = client.post("/v1/jobfair/passport/revoke", headers=h2,
                     json={"event_id": event_id, "short_id": "d1e2"})
    assert rv.status_code == 200 and rv.get_json()["revoked_count"] == 0
    assert len(_active_rows("d1e2")) == 1  # 原会话仍在


def test_rule3_close_event_revokes_all_sessions(client):
    """活动结束：本场所有 active 会话统一失效，重新 open 不复活。"""
    _, org = _register(client, "v-org13@test.com")
    event_id = _open_event(client, org)
    for sid in ("e1f2", "e2f3"):
        client.post("/v1/jobfair/check-in/visitor",
                    json={"event_id": event_id, "short_id": sid})
    _, h = _register(client, "v-close@test.com")
    for sid in ("e1f2", "e2f3"):
        b = client.post("/v1/jobfair/passport/bind", headers=h,
                        json={"event_id": event_id, "short_id": sid})
        assert b.status_code == 200, b.get_json()
    assert len(_active_rows("e1f2")) == 1 and len(_active_rows("e2f3")) == 1

    resp = client.post(f"/v1/jobfair/events/{event_id}/close", headers=org)
    assert resp.status_code == 200, resp.get_json()
    assert _active_rows("e1f2") == [] and _active_rows("e2f3") == []

    # 重新 open 不复活旧会话
    client.post(f"/v1/jobfair/events/{event_id}/open", headers=org)
    assert _active_rows("e1f2") == []
    # 活动已关闭时也不允许新建绑定会话
    client.post(f"/v1/jobfair/events/{event_id}/close", headers=org)
    b = client.post("/v1/jobfair/passport/bind", headers=h,
                    json={"event_id": event_id, "short_id": "e1f2"})
    assert b.status_code == 403
