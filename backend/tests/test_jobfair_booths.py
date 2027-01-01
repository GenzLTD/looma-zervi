"""展位牌 MVP 契约测试（2027-01-01）。

覆盖：
  * ① QCC 状态前缀匹配修复（"存续（在营、开业、在册）" 不再被误杀）
  * ② companies.short_name / short_name_source boot 迁移（旧库补列）
  * ③ GET /v1/jobfair/events/<id>/booths 公开匿名只读展位表
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import pytest

from src.credit.jobfair_verify import reset_verify_cache
from src.credit.qcc_client import QccCreditReport
from src.db.manager import DatabaseManager


# ── ① QCC 状态前缀匹配 ────────────────────────────────────────────────────

def _report_with_status(status: str) -> QccCreditReport:
    r = QccCreditReport()
    r.company.company_name = "某公司"
    r.company.credit_code = "91440300MA5DA1234X"
    r.company.status = status
    return r


@pytest.fixture(autouse=True)
def _clean_cache():
    reset_verify_cache()
    yield
    reset_verify_cache()


def test_qcc_status_with_parenthetical_suffix_is_operating(monkeypatch):
    """QCC 实际返回 "存续（在营、开业、在册）" 带括号长串，前缀匹配应放行。"""
    import src.credit.jobfair_verify as jv

    monkeypatch.setattr(
        "src.credit.jobfair_verify.check_company_credit",
        lambda company_name, **kw: _report_with_status("存续（在营、开业、在册）"),
    )
    out = jv.verify_companies_for_jobfair(["某公司"], allow_network=True)
    assert out["某公司"]["verified"] is True
    assert out["某公司"]["source"] == "qcc"


@pytest.mark.parametrize("status", ["注销", "吊销，未注销", "停业", "清算", "迁出"])
def test_qcc_non_operating_statuses_still_rejected(monkeypatch, status):
    import src.credit.jobfair_verify as jv

    monkeypatch.setattr(
        "src.credit.jobfair_verify.check_company_credit",
        lambda company_name, **kw: _report_with_status(status),
    )
    out = jv.verify_companies_for_jobfair(["某公司"], allow_network=True)
    assert out["某公司"]["verified"] is False
    assert out["某公司"]["source"] == "status_not_operating"


# ── ② boot 迁移补列 ────────────────────────────────────────────────────────

def test_migration_adds_short_name_to_legacy_db():
    """旧库 companies 没有 short_name 列时，init_schema 幂等补列。"""
    import shutil
    import tempfile

    tmp = tempfile.mkdtemp(prefix="booth-legacy-")
    legacy = Path(tmp) / "legacy.db"
    conn = sqlite3.connect(legacy)
    conn.execute(
        """CREATE TABLE companies (
               id TEXT PRIMARY KEY, name TEXT NOT NULL,
               booth_no TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')))"""
    )
    conn.execute("INSERT INTO companies (id, name, booth_no) VALUES ('c1', '华为', 'B001')")
    conn.commit()
    conn.close()

    db = DatabaseManager(str(legacy))
    db.init_schema()

    conn = sqlite3.connect(legacy)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)")}
    name, source = conn.execute(
        "SELECT short_name, short_name_source FROM companies WHERE id='c1'"
    ).fetchone()
    conn.close()
    shutil.rmtree(tmp, ignore_errors=True)
    assert "short_name" in cols and "short_name_source" in cols
    assert name == "" and source == ""  # 默认空串，不碰数据


def test_migration_idempotent_on_fresh_db(app, client):
    """split 模式（默认）：首个请求触发 ensure_scope，companies 从 DDL 直建，
    两列天然存在；DatabaseManager.init_schema（legacy 路径）重复执行不报错。"""
    assert client.get("/healthz").status_code in (200, 404)  # 触发 before_request 建表
    with app.app_context():
        conn = sqlite3.connect(app.config["DATABASE_PATH"])
        cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)")}
        conn.close()
    assert "short_name" in cols and "short_name_source" in cols
    # legacy 路径幂等（duplicate column 被吞掉）
    db = DatabaseManager(app.config["DATABASE_PATH"])
    db.init_schema()


# ── ③ /events/<id>/booths ────────────────────────────────────────────────

def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _open_event(client, headers, name: str = "展位场") -> str:
    resp = client.post("/v1/jobfair/events", headers=headers, json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["event"]["id"]


def _seed_companies(client, headers) -> dict:
    """seed-demo 造企业，返回 name -> id。"""
    resp = client.post("/v1/companies/seed-demo", headers=headers)
    assert resp.status_code == 201, resp.get_json()
    rows = client.get("/v1/companies", headers=headers).get_json()
    items = rows.get("companies") or rows.get("items") or rows
    return {c["name"]: c["id"] for c in items}


def _attach(client, headers, event_id: str, ids: list[str]):
    resp = client.post(
        f"/v1/jobfair/events/{event_id}/companies", headers=headers,
        json={"company_ids": ids},
    )
    assert resp.status_code in (200, 201), resp.get_json()


def _set_booth(app, company_id: str, booth: str, short: str = "", source: str = ""):
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute(
                "UPDATE companies SET booth_no=?, short_name=?, short_name_source=? WHERE id=?",
                (booth, short, source, company_id),
            )


def test_booths_requires_no_auth_and_returns_sorted_booths(client, app):
    _, headers = _register(client, "booth-org@test.com")
    event_id = _open_event(client, headers)
    ids = _seed_companies(client, headers)
    picked = list(ids.items())[:3]
    _attach(client, headers, event_id, [cid for _, cid in picked])
    _set_booth(app, picked[0][1], "B002", short="华为", source="manual")
    _set_booth(app, picked[1][1], "A010", short="", source="")
    _set_booth(app, picked[2][1], "")  # 无展位号：不得出现在展位表

    # 无鉴权头访问
    resp = client.get(f"/v1/jobfair/events/{event_id}/booths")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["event_id"] == event_id
    assert body["event_status"] == "open"
    assert body["count"] == 2
    booths = body["booths"]
    assert [b["booth_no"] for b in booths] == ["A010", "B002"]  # 按 booth_no 排序
    assert booths[1]["short_name"] == "华为"
    assert booths[0]["short_name"] == ""          # 未回填回落空串，不拿全称凑数
    assert {b["name"] for b in booths} <= set(ids)  # 全称来自登记企业


def test_booths_404_on_missing_event(client):
    resp = client.get("/v1/jobfair/events/00000000-0000-0000-0000-00000000dead/booths")
    assert resp.status_code == 404


def test_booths_empty_event_returns_zero(client, app):
    _, headers = _register(client, "booth-empty@test.com")
    event_id = _open_event(client, headers)
    resp = client.get(f"/v1/jobfair/events/{event_id}/booths")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["count"] == 0 and body["booths"] == []


def test_booths_closed_event_still_readable(client, app):
    """已关闭场次仍返回数据，event_status=closed 供端上降级。"""
    _, headers = _register(client, "booth-closed@test.com")
    event_id = _open_event(client, headers)
    ids = _seed_companies(client, headers)
    cid = next(iter(ids.values()))
    _attach(client, headers, event_id, [cid])
    _set_booth(app, cid, "C001", short="大疆", source="rule")
    assert client.post(
        f"/v1/jobfair/events/{event_id}/close", headers=headers
    ).status_code in (200, 201)

    resp = client.get(f"/v1/jobfair/events/{event_id}/booths")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["event_status"] == "closed"
    assert body["count"] == 1 and body["booths"][0]["short_name"] == "大疆"


def test_booths_manual_source_never_leaks_short_into_empty(client, app):
    """manual 覆盖行原样返回；regression：short_name NULL 视同空串。"""
    _, headers = _register(client, "booth-manual@test.com")
    event_id = _open_event(client, headers)
    ids = _seed_companies(client, headers)
    cid = next(iter(ids.values()))
    _attach(client, headers, event_id, [cid])
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute("UPDATE companies SET short_name=NULL WHERE id=?", (cid,))
    resp = client.get(f"/v1/jobfair/events/{event_id}/booths")
    assert resp.status_code == 200
    assert resp.get_json()["booths"][0]["short_name"] == ""


def test_booths_degrades_on_unmigrated_db(client, app):
    """旧库没跑回填迁移（无 short_name 列）时端点降级为空简称，不 500。"""
    _, headers = _register(client, "booth-legacy@test.com")
    event_id = _open_event(client, headers)
    ids = _seed_companies(client, headers)
    cid = next(iter(ids.values()))
    _attach(client, headers, event_id, [cid])
    _set_booth(app, cid, "B001", short="华为", source="manual")
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute("ALTER TABLE companies DROP COLUMN short_name")
            conn.execute("ALTER TABLE companies DROP COLUMN short_name_source")

    resp = client.get(f"/v1/jobfair/events/{event_id}/booths")
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["count"] == 1
    assert body["booths"][0]["short_name"] == ""
    assert isinstance(body["booths"][0]["name"], str)
