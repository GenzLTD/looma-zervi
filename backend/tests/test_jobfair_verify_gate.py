"""QCC 甄别放行门：登录 + 已授权 jobseeker_core + 有在线简历。

产品约定：企查查（付费数据源）不当作招聘会列表的公共后端。此前任何请求都会
为池内所有企业批量外呼，106 上池子 3416 条 / 929 家时首屏稳定 6s 以上。
现在只有满足三项条件的用户才放行实时甄别，其余一律只读缓存。

本文件只验证门本身；甄别链路与排序见 test_jobfair_qcc_priority.py。
"""
from __future__ import annotations

import json

import pytest

from src.credit.jobfair_verify import reset_verify_cache
from src.credit.qcc_client import QccCreditReport, QccMcpError
from src.db.manager import DatabaseManager


@pytest.fixture(autouse=True)
def _clean_verify_cache():
    reset_verify_cache()
    yield
    reset_verify_cache()


def _mock_qcc_all_ok(monkeypatch) -> list:
    """所有企业都「在营」，任何外呼都会记录到返回的 list 里。"""
    calls: list = []

    def _fake_check(company_name: str, **_kwargs) -> QccCreditReport:
        calls.append(company_name)
        report = QccCreditReport()
        report.company.company_name = company_name
        report.company.credit_code = "91440300MA5DA1234X"
        report.company.status = "存续"
        return report

    monkeypatch.setattr("src.credit.jobfair_verify.check_company_credit", _fake_check)
    return calls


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
        "/v1/compliance/consent/grant", headers=headers, json={"scope": "jobseeker_core"}
    )
    assert resp.status_code == 200, resp.get_json()


def _seed_companies(client) -> None:
    _, headers = _register(client, "gate-seeder@test.com")
    seed = client.post("/v1/companies/seed-demo", headers=headers)
    assert seed.status_code == 201, seed.get_json()


def _insert_online_resume(app, user_id: str) -> None:
    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO online_resumes (id, user_id, doc, last_saved_at)
               VALUES (?, ?, ?, ?)""",
            (
                f"or-{user_id}",
                user_id,
                json.dumps({"basic": {"name": "测试用户"}}, ensure_ascii=False),
                "2026-12-12T12:00:00Z",
            ),
        )


def test_anonymous_list_never_calls_qcc(client, monkeypatch):
    """未登录：只读缓存，零外呼，但列表数据照常返回。"""
    _seed_companies(client)
    calls = _mock_qcc_all_ok(monkeypatch)

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert resp.status_code == 200, resp.get_json()
    jobs = resp.get_json()["jobs"]
    assert len(jobs) == 5
    assert calls == [], f"未登录请求不应外呼 QCC，实际 {calls}"
    assert all(j["company_verified"] is False for j in jobs)


def test_logged_in_without_consent_never_calls_qcc(client, monkeypatch):
    """已登录但未授权 jobseeker_core：仍不放行。"""
    _seed_companies(client)
    _, headers = _register(client, "gate-noconsent@test.com")
    calls = _mock_qcc_all_ok(monkeypatch)

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"}, headers=headers)
    assert resp.status_code == 200
    assert calls == [], f"未授权不应外呼 QCC，实际 {calls}"
    assert all(j["company_verified"] is False for j in resp.get_json()["jobs"])


def test_consented_without_online_resume_never_calls_qcc(client, monkeypatch):
    """已登录 + 已授权，但没有在线简历：不放行。"""
    _seed_companies(client)
    _, headers = _register(client, "gate-noresume@test.com")
    _grant_core(client, headers)
    calls = _mock_qcc_all_ok(monkeypatch)

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"}, headers=headers)
    assert resp.status_code == 200
    assert calls == [], f"无在线简历不应外呼 QCC，实际 {calls}"
    assert all(j["company_verified"] is False for j in resp.get_json()["jobs"])


def test_consented_with_online_resume_calls_qcc(app, client, monkeypatch):
    """登录 + 授权 + 有在线简历：放行实时甄别。"""
    _seed_companies(client)
    uid, headers = _register(client, "gate-withresume@test.com")
    _grant_core(client, headers)
    _insert_online_resume(app, uid)
    calls = _mock_qcc_all_ok(monkeypatch)

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"}, headers=headers)
    assert resp.status_code == 200, resp.get_json()
    assert calls, "满足三项条件应放行甄别"
    assert any(j["company_verified"] is True for j in resp.get_json()["jobs"])
