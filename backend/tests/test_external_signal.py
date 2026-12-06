"""G-P2 external_signal：IDE 会话密度 → 周级时间线信号。

纪律（联合计划 G-P2）：
- external_signal 属契约 phase1_stub，需 EXTERNAL_SIGNAL_ENABLED 显式开启，默认关；
- 只记周级计数（会话数/轮次/活跃天数/项目数），不落对话原文与 PII；
- 幂等：同一周重复导入只更新，不产生重复事件；
- confidence 低于自评（manual self_report=0.45 → external=0.4）。
"""
from __future__ import annotations

from src.timeline.external_signal import (
    aggregate_sessions_by_week,
    record_external_week_density,
)


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


# ---------------------------------------------------------------- 聚合纯函数


def test_aggregate_groups_by_iso_monday_week():
    sessions = [
        # 2026-11-30 是周一，11-30 ~ 12-06 同一周
        {"timestamp": "2026-11-30T09:00:00", "turn_count": 10, "project": "a"},
        {"timestamp": "2026-12-01T20:00:00", "turn_count": 5, "project": "a"},
        {"timestamp": "2026-12-06T23:00:00", "turn_count": 3, "project": "b"},
        # 2026-12-07 是下周一
        {"timestamp": "2026-12-07T10:00:00", "turn_count": 7, "project": "b"},
    ]
    weeks = aggregate_sessions_by_week(sessions)
    assert [w["week_start"] for w in weeks] == ["2026-11-30", "2026-12-07"]
    first = weeks[0]
    assert first["sessions_count"] == 3
    assert first["turns_count"] == 18
    assert first["active_days"] == 3  # 11-30 / 12-01 / 12-06
    assert first["projects_count"] == 2
    assert first["first_at"] == "2026-11-30T09:00:00"
    assert first["last_at"] == "2026-12-06T23:00:00"
    assert weeks[1]["sessions_count"] == 1


def test_aggregate_skips_invalid_timestamps():
    sessions = [
        {"turn_count": 10},                          # 无时间戳
        {"timestamp": "not-a-date", "turn_count": 1},  # 解析失败
        {"timestamp": "", "turn_count": 2},
    ]
    assert aggregate_sessions_by_week(sessions) == []
    # 输入元素带对话内容键也不消费、不外带
    weeks = aggregate_sessions_by_week(
        [{"timestamp": "2026-11-30T09:00:00", "turn_count": 1, "text": "原文"}]
    )
    assert "text" not in weeks[0]


# ---------------------------------------------------------------- 路由门控


def test_bridge_disabled_by_default(client):
    _, headers = _register(client, "ext-off@test.com")
    resp = client.post(
        "/v1/timeline/bridge/external",
        headers=headers,
        json={"sessions": [{"timestamp": "2026-11-30T09:00:00", "turn_count": 5}]},
    )
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "external_signal_disabled"

    # 手动 /v1/timeline/events 也不接受 external_signal（phase1_stub 不开放手写）
    manual = client.post(
        "/v1/timeline/events",
        headers=headers,
        json={"event_kind": "external_signal", "title": "x"},
    )
    assert manual.status_code == 400
    assert manual.get_json()["error"] == "invalid_event_kind"


def test_bridge_requires_valid_sessions(client):
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = True
    _, headers = _register(client, "ext-empty@test.com")
    resp = client.post(
        "/v1/timeline/bridge/external",
        headers=headers,
        json={"sessions": [{"turn_count": 5}]},
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"] == "no_valid_sessions"


# ---------------------------------------------------------------- 写入链路


def test_bridge_writes_week_density_events(client):
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = True
    _, headers = _register(client, "ext-on@test.com")

    sessions = [
        {"timestamp": "2026-11-30T09:00:00", "turn_count": 10, "project": "proj-a"},
        {"timestamp": "2026-12-02T14:00:00", "turn_count": 6, "project": "proj-a"},
        {"timestamp": "2026-12-07T10:00:00", "turn_count": 7, "project": "proj-b"},
    ]
    resp = client.post(
        "/v1/timeline/bridge/external", headers=headers, json={"sessions": sessions}
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["ok"] is True
    assert body["weeks"] == 2
    assert body["events_written"] == 2

    listed = client.get("/v1/timeline", headers=headers)
    assert listed.status_code == 200
    items = listed.get_json()["items"]
    ext = [e for e in items if e["event_kind"] == "external_signal"]
    assert len(ext) == 2
    for e in ext:
        assert e["source_system"] == "external"
        assert e["signal_quality"] == "external"
        assert e["weight_role"] == "evidence"
        assert e["visibility"] == "private"
        assert e["confidence"] < 0.45  # 低于自评（manual self_report=0.45）
        # payload 只有计数键，无原文
        assert set(e["payload"].keys()) == {
            "tool", "week_start", "sessions_count",
            "turns_count", "active_days", "projects_count",
        }

    by_week = {e["payload"]["week_start"]: e["payload"] for e in ext}
    assert by_week["2026-11-30"]["sessions_count"] == 2
    assert by_week["2026-11-30"]["turns_count"] == 16
    assert by_week["2026-11-30"]["active_days"] == 2
    assert by_week["2026-11-30"]["projects_count"] == 1

    # growth 输出包含外部信号（全链路：sessions → timeline → growth）
    growth = client.get("/v1/timeline/growth", headers=headers)
    assert growth.status_code == 200
    assert growth.get_json()["event_count"] >= 2


def test_bridge_idempotent_same_weeks(client):
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = True
    _, headers = _register(client, "ext-idem@test.com")
    sessions = [
        {"timestamp": "2026-11-30T09:00:00", "turn_count": 10, "project": "p"},
    ]

    first = client.post(
        "/v1/timeline/bridge/external", headers=headers, json={"sessions": sessions}
    )
    assert first.status_code == 200
    assert first.get_json()["events_written"] == 1

    # 同一周重复导入：仍是 1 条事件（upsert 更新而非新建）
    second = client.post(
        "/v1/timeline/bridge/external", headers=headers, json={"sessions": sessions}
    )
    assert second.status_code == 200
    assert second.get_json()["events_written"] == 1

    items = client.get("/v1/timeline", headers=headers).get_json()["items"]
    ext = [e for e in items if e["event_kind"] == "external_signal"]
    assert len(ext) == 1

    # 计数变化后再导入：事件数仍为 1，但 payload 更新为最新计数
    updated = [
        {"timestamp": "2026-11-30T09:00:00", "turn_count": 3, "project": "p"},
        {"timestamp": "2026-12-01T11:00:00", "turn_count": 4, "project": "p"},
        {"timestamp": "2026-12-02T15:00:00", "turn_count": 5, "project": "q"},
    ]
    third = client.post(
        "/v1/timeline/bridge/external", headers=headers, json={"sessions": updated}
    )
    assert third.status_code == 200
    assert third.get_json()["events_written"] == 1

    items = client.get("/v1/timeline", headers=headers).get_json()["items"]
    ext = [e for e in items if e["event_kind"] == "external_signal"]
    assert len(ext) == 1
    payload = ext[0]["payload"]
    assert payload["sessions_count"] == 3
    assert payload["turns_count"] == 12
    assert payload["active_days"] == 3
    assert payload["projects_count"] == 2


def test_bridge_drops_unexpected_session_keys(client):
    """会话元素里的内容/PII 键一律丢弃，payload 不外带。"""
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = True
    _, headers = _register(client, "ext-pii@test.com")
    sessions = [
        {
            "timestamp": "2026-11-30T09:00:00",
            "turn_count": 4,
            "project": "p",
            "text": "对话原文不应入库",
            "email": " leak@test.com ",
            "token": "sk-secret",
        }
    ]
    resp = client.post(
        "/v1/timeline/bridge/external", headers=headers, json={"sessions": sessions}
    )
    assert resp.status_code == 200, resp.get_json()
    items = client.get("/v1/timeline", headers=headers).get_json()["items"]
    ext = [e for e in items if e["event_kind"] == "external_signal"][0]
    dumped = str(ext["payload"]) + ext["summary"] + ext["title"]
    assert "对话原文" not in dumped
    assert "leak@test.com" not in dumped
    assert "sk-secret" not in dumped


def test_record_external_week_density_gated_by_config(client):
    """开关关闭时模块级写入直接返回 None，不产生事件。"""
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = False
    _, headers = _register(client, "ext-gate@test.com")
    db = client.application._db
    row = record_external_week_density(
        db,
        "ext-gate-user",
        {"week_start": "2026-11-30", "sessions_count": 1, "turns_count": 2,
         "active_days": 1, "projects_count": 1},
    )
    assert row is None


def test_bridge_string_false_config_means_disabled(client):
    """配置被塞进字符串 "false" 时不得误判为开启（bool("false") 为真的坑）。"""
    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = "false"
    _, headers = _register(client, "ext-strfalse@test.com")
    resp = client.post(
        "/v1/timeline/bridge/external",
        headers=headers,
        json={"sessions": [{"timestamp": "2026-11-30T09:00:00", "turn_count": 5}]},
    )
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "external_signal_disabled"


def test_bridge_rejects_over_limit_sessions(client):
    """超过 MAX_BRIDGE_SESSIONS 显式 413 拒绝，不静默截断。"""
    from src.timeline.external_signal import MAX_BRIDGE_SESSIONS

    client.application.config["EXTERNAL_SIGNAL_ENABLED"] = True
    _, headers = _register(client, "ext-limit@test.com")
    resp = client.post(
        "/v1/timeline/bridge/external",
        headers=headers,
        json={"sessions": [{"turn_count": 1}] * (MAX_BRIDGE_SESSIONS + 1)},
    )
    assert resp.status_code == 413
    assert resp.get_json()["error"] == "too_many_sessions"
