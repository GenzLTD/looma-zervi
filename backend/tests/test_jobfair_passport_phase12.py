"""
106 母舰接入 Phase 1–2 本地仿真契约测试。

覆盖两个新接口：
  * GET /v1/jobfair/passport/view —— 压成 result_show 五字段（提案 §5.2）
  * GET /j/<event_id>?short_id=  —— NTAG 入口落地页（提案 §5.1）

以及 Phase 1 前置配置开关 PUT /v1/app-config/jobfair 的可达性。
"""
from __future__ import annotations

import os
import sqlite3
import uuid


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _open_event(client, headers, name: str = "护照入场场") -> str:
    resp = client.post("/v1/jobfair/events", headers=headers, json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["event"]["status"] == "open"
    return resp.get_json()["event"]["id"]


def _checkin(client, event_id: str, short_id: str = "a1b2") -> dict:
    resp = client.post(
        "/v1/jobfair/check-in/visitor",
        json={"event_id": event_id, "short_id": short_id},
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def _conn():
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    return conn


def _checkin_count() -> int:
    conn = _conn()
    n = conn.execute("SELECT COUNT(*) FROM jobfair_checkins").fetchone()[0]
    conn.close()
    return n


def _sql(app, statement: str, params=()):
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute(statement, params)


# ── /v1/jobfair/passport/view ────────────────────────────────────────────

def test_passport_view_requires_valid_short_id(client):
    assert client.get("/v1/jobfair/passport/view").status_code == 400
    assert client.get("/v1/jobfair/passport/view?short_id=a-b").status_code == 400
    assert client.get("/v1/jobfair/passport/view?short_id=abc").status_code == 400
    assert _checkin_count() == 0  # 只读，不建行


def test_passport_view_empty_state_is_explicit_and_auth_free(client):
    resp = client.get("/v1/jobfair/passport/view?short_id=beef")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert set(body) == {"kind", "headline", "lines", "status", "ttl_s"}
    assert body["kind"] == "jobfair.checkin"
    assert body["status"] == "empty"
    assert body["lines"] == []
    assert 30 <= body["ttl_s"] <= 600
    assert "未找到" in body["headline"]


def _assert_display_contract(body: dict):
    assert set(body) == {"kind", "headline", "lines", "status", "ttl_s"}
    assert body["kind"] == "jobfair.checkin"
    assert len(body["headline"]) <= 24
    assert len(body["lines"]) <= 3
    assert all(len(line) <= 20 for line in body["lines"])
    assert len(body["status"]) <= 16
    assert 30 <= body["ttl_s"] <= 600
    # 不含 PII / 标识字段
    for forbidden in ("short_id", "user_id", "event_id", "checkin_id",
                      "resume", "phone", "token", "school", "major"):
        assert forbidden not in body


def test_passport_view_shape_after_visitor_checkin(client):
    _, org = _register(client, "pv-org@test.com")
    event_id = _open_event(client, org)
    _checkin(client, event_id, "cafe")

    resp = client.get("/v1/jobfair/passport/view?short_id=cafe")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    _assert_display_contract(body)
    assert "入场" in body["headline"]
    assert any("入场" in line for line in body["lines"])
    assert _checkin_count() == 1  # 视图只读


def test_passport_view_event_id_scoping(client):
    _, org = _register(client, "pv-scope@test.com")
    e1 = _open_event(client, org, "场次一")
    e2 = _open_event(client, org, "场次二")
    _checkin(client, e1, "d4e5")

    ok = client.get(f"/v1/jobfair/passport/view?short_id=d4e5&event_id={e1}")
    assert ok.status_code == 200 and ok.get_json()["status"] != "empty"
    other = client.get(f"/v1/jobfair/passport/view?short_id=d4e5&event_id={e2}")
    assert other.get_json()["status"] == "empty"  # 不泄露别的场次


def test_passport_view_reflects_bind_and_revoke(client, app):
    _, org = _register(client, "pv-bind@test.com")
    event_id = _open_event(client, org)
    _checkin(client, event_id, "face")
    seeker_id, headers = _register(client, "pv-seeker@test.com")
    bind = client.post(
        "/v1/jobfair/passport/bind",
        headers=headers, json={"event_id": event_id, "short_id": "face"},
    )
    assert bind.status_code == 200, bind.get_json()
    active = client.get("/v1/jobfair/passport/view?short_id=face").get_json()
    _assert_display_contract(active)
    assert "已绑定" in active["status"]

    revoke = client.post(
        "/v1/jobfair/passport/revoke",
        headers=headers, json={"event_id": event_id, "short_id": "face"},
    )
    assert revoke.status_code == 200, revoke.get_json()
    revoked = client.get("/v1/jobfair/passport/view?short_id=face").get_json()
    assert revoked["status"] == "degraded"


def test_passport_view_degraded_when_event_closed(client):
    _, org = _register(client, "pv-close@test.com")
    event_id = _open_event(client, org)
    _checkin(client, event_id, "babe")
    assert client.post(
        f"/v1/jobfair/events/{event_id}/close", headers=org
    ).status_code == 200
    body = client.get("/v1/jobfair/passport/view?short_id=babe").get_json()
    _assert_display_contract(body)
    assert body["status"] == "degraded"
    assert any("结束" in line for line in body["lines"])


def test_passport_view_clips_long_event_name(client, app):
    _, org = _register(client, "pv-clip@test.com")
    event_id = _open_event(client, org)
    long_name = "超长招聘会名称" * 8
    _sql(app, "UPDATE jobfair_events SET name = ? WHERE id = ?", (long_name, event_id))
    _checkin(client, event_id, "feed")
    body = client.get("/v1/jobfair/passport/view?short_id=feed").get_json()
    _assert_display_contract(body)


def test_passport_view_uses_real_company_count(client, app):
    _, org = _register(client, "pv-company@test.com")
    event_id = _open_event(client, org)
    _sql(app, "INSERT INTO companies (id, name) VALUES (?, ?)", ("company-x", "示例企业"))
    attached = client.post(
        f"/v1/jobfair/events/{event_id}/companies",
        headers=org, json={"company_id": "company-x"},
    )
    assert attached.status_code == 200, attached.get_json()
    _checkin(client, event_id, "abcd")
    body = client.get("/v1/jobfair/passport/view?short_id=abcd").get_json()
    _assert_display_contract(body)
    assert any("1 家企业" in line for line in body["lines"])


def test_endpoints_inventory_includes_view_and_landing(client):
    groups = client.get("/v1/endpoints").get_json()["endpoints"]
    assert "GET /v1/jobfair/passport/view" in groups["jobfair"]
    # 根路径路由由动态清单归到 _sys，不应污染任何 /v1/ 业务组。
    assert "GET /j/<event_id>" in groups["_sys"]
    assert all("/j/" not in r for key, group in groups.items() if key != "_sys" for r in group)


# ── /j/<event_id> 落地页 ─────────────────────────────────────────────────

def test_landing_page_is_read_only(client):
    _, org = _register(client, "jp-org@test.com")
    event_id = _open_event(client, org, "春季招聘会")
    resp = client.get(f"/j/{event_id}?short_id=a1b2")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "春季招聘会" in html
    assert "确认入场签到" in html
    assert "check-in/visitor" in html
    assert _checkin_count() == 0  # 打开页面绝不建行


def test_landing_page_requires_explicit_click(client):
    _, org = _register(client, "jp-click@test.com")
    event_id = _open_event(client, org)
    html = client.get(f"/j/{event_id}?short_id=beef").get_data(as_text=True)
    assert "addEventListener('click'" in html
    assert "DOMContentLoaded" not in html  # 无自动触发
    assert "fetch('/v1/jobfair/check-in/visitor'" in html
    assert _checkin_count() == 0


def test_landing_page_rejects_bad_short_id(client):
    _, org = _register(client, "jp-bad@test.com")
    event_id = _open_event(client, org)
    for url in (f"/j/{event_id}", f"/j/{event_id}?short_id=a-b",
                f"/j/{event_id}?short_id=abc"):
        html = client.get(url).get_data(as_text=True)
        assert "无法入场" in html
        assert "无法签到" in html
    assert _checkin_count() == 0


def test_landing_page_missing_and_closed_event(client):
    _, org = _register(client, "jp-state@test.com")
    event_id = _open_event(client, org)
    assert "招聘会不存在" in client.get("/j/no-such-event?short_id=a1b2").get_data(as_text=True)
    assert client.post(f"/v1/jobfair/events/{event_id}/close", headers=org).status_code == 200
    html = client.get(f"/j/{event_id}?short_id=a1b2").get_data(as_text=True)
    assert "本场已结束" in html
    assert "无法签到" in html
    assert _checkin_count() == 0


def test_landing_page_ignores_extra_query_fields(client):
    _, org = _register(client, "jp-extra@test.com")
    event_id = _open_event(client, org)
    html = client.get(
        f"/j/{event_id}?short_id=cafe&token=SECRET_TOKEN&resume=PRIVATE_RESUME"
        "&profile=PRIVATE_PROFILE&school=PRIVATE_SCHOOL"
    ).get_data(as_text=True)
    for leak in ("SECRET_TOKEN", "PRIVATE_RESUME", "PRIVATE_PROFILE", "PRIVATE_SCHOOL"):
        assert leak not in html
    assert _checkin_count() == 0


def test_landing_page_escapes_event_name(client, app):
    _, org = _register(client, "jp-xss@test.com")
    event_id = _open_event(client, org)
    _sql(app, "UPDATE jobfair_events SET name = ? WHERE id = ?",
         ("<script>alert(1)</script>", event_id))
    html = client.get(f"/j/{event_id}?short_id=face").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ── Phase 1 前置配置开关 ─────────────────────────────────────────────────

def test_app_config_jobfair_switch_can_be_enabled(client, app):
    assert client.get("/v1/app-config/jobfair").get_json()["enabled"] is False
    user_id, headers = _register(client, "jp-admin@test.com")
    _sql(app, "UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
    put = client.put(
        "/v1/app-config/jobfair", headers=headers,
        json={"enabled": True, "title": "招聘会专区", "subtitle": "护照入场"},
    )
    assert put.status_code == 200, put.get_json()
    cfg = client.get("/v1/app-config/jobfair").get_json()
    assert cfg["enabled"] is True
    assert cfg["title"] == "招聘会专区"
