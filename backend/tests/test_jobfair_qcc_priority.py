"""招聘会现场优先：QCC 主体甄别复用链路与优先级规则。

规则（与产品约定一致）：
- 默认 /v1/jobs/list 与默认 /match 不触碰 QCC；
- 招聘会场景下「已核实」= QCC 统一社会信用代码非空且在营，且线下参会才抬优先级；
- QCC 不可用/查不到/状态非在营 → 未核实、不抬优先级、不走大模型兜底；
- 甄别结果缓存复用，同一企业不重复打 QCC。
"""
from __future__ import annotations

import pytest

from src.credit import jobfair_verify
from src.credit.jobfair_verify import reset_verify_cache
from src.credit.qcc_client import QccCompanyInfo, QccCreditReport, QccMcpError


@pytest.fixture(autouse=True)
def _clean_verify_cache():
    reset_verify_cache()
    yield
    reset_verify_cache()


@pytest.fixture(autouse=True)
def _allow_verify_network(monkeypatch):
    """本文件验证甄别链路与优先级，绕过「登录+授权+有在线简历」放行门。

    放行门本身由 test_jobfair_verify_gate 覆盖；这里不重复造授权/简历数据。
    """
    monkeypatch.setattr("src.api.routes.jobs_routes._jobfair_verify_gate", lambda: True)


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
    started = client.post("/v1/jobs/seeking/start", headers=headers)
    assert started.status_code == 200, started.get_json()


def _seed_companies(client) -> None:
    _, headers = _register(client, "company-seeder@test.com")
    seed = client.post("/v1/companies/seed-demo", headers=headers)
    assert seed.status_code == 201, seed.get_json()
    assert seed.get_json()["inserted"] == 7


def _mock_qcc(monkeypatch, behaviors: dict, calls: list) -> None:
    """behaviors: {company_name: (status, credit_code) | "error" | "empty"}。

    未列出的企业一律 QccMcpError（不可用），杜绝意外外呼。
    """

    def _fake_check(company_name: str, **_kwargs) -> QccCreditReport:
        calls.append(company_name)
        behavior = behaviors.get(company_name, "error")
        report = QccCreditReport()
        if behavior == "error":
            raise QccMcpError(f"[company] RPC call failed: timeout {company_name}")
        if behavior == "empty":
            return report
        status, credit_code = behavior
        report.company = QccCompanyInfo(
            company_name=company_name,
            credit_code=credit_code,
            status=status,
        )
        return report

    monkeypatch.setattr(jobfair_verify, "check_company_credit", _fake_check)


# ---------------------------------------------------------------- 默认路径隔离


def test_default_list_never_touches_qcc(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(monkeypatch, {}, calls := [])

    resp = client.get("/v1/jobs/list")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["jobs"]
    assert "company_verified" not in body["jobs"][0]
    assert "attendance" not in body["jobs"][0]
    assert calls == []


def test_match_without_scene_is_untouched(client, monkeypatch):
    _, headers = _register(client, "match-plain@test.com")
    _grant_core(client, headers)
    _seed_companies(client)
    _mock_qcc(monkeypatch, {}, calls := [])

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "前端开发 React Vue 三年经验"},
    )
    assert resp.status_code == 200, resp.get_json()
    matches = resp.get_json()["matches"]
    assert matches
    for m in matches:
        assert "company_verified" not in m
        assert "on_site_priority" not in m
    assert calls == []


# ---------------------------------------------------------------- 招聘会列表


def test_jobfair_list_verified_on_site_first(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"字节跳动": ("存续", "91440300MA5DA1234X")},
        calls := [],
    )

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    jobs = body["jobs"]
    assert len(jobs) == 5

    # 已核实且线下参会（字节跳动 A012 online_offline）排到最前。
    assert jobs[0]["company"] == "字节跳动"
    assert jobs[0]["company_verified"] is True
    assert jobs[0]["attendance"] == "online_offline"
    assert jobs[0]["boothNo"] == "A012"

    # 排序口径：线下参会优先（不依赖外部数据源），同为线下时已核实排前。
    # 阿里是 online_only，即使已核实也排在所有线下企业之后。
    assert [j["company"] for j in jobs[1:]] == ["腾讯", "华为", "美团", "阿里"]
    for j in jobs[1:]:
        assert j["company_verified"] is False
    assert jobs[-1]["attendance"] == "online_only"

    # 甄别只发生在岗位出现的企业上（5 家），不扫全表。
    assert set(calls) == {"字节跳动", "腾讯", "华为", "阿里", "美团"}
    assert len(calls) == 5
    assert body["counts"] == {"online_offline": 4, "online_only": 1}


def test_jobfair_list_online_only_verified_not_boosted(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"阿里": ("存续", "91330100MA5DA5678Y")},
        calls := [],
    )

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert resp.status_code == 200
    jobs = resp.get_json()["jobs"]

    # 阿里已核实但纯线上参会：标注 True，但线下参会才是排序主键，故排到末尾。
    by_company = {j["company"]: j for j in jobs}
    assert by_company["阿里"]["company_verified"] is True
    assert by_company["阿里"]["attendance"] == "online_only"
    assert [j["company"] for j in jobs] == ["字节跳动", "腾讯", "华为", "美团", "阿里"]


def test_jobfair_list_closed_status_not_verified(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"字节跳动": ("注销", "91440300MA5DA1234X")},
        calls := [],
    )

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert resp.status_code == 200
    jobs = resp.get_json()["jobs"]

    by_company = {j["company"]: j for j in jobs}
    # 信用代码在但状态已注销：不算在营主体，不抬优先级。
    assert by_company["字节跳动"]["company_verified"] is False
    assert jobs[0]["company"] == "字节跳动"  # 原序未动


def test_jobfair_list_qcc_down_keeps_order(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(monkeypatch, {}, calls := [])  # 全部 QccMcpError

    resp = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert resp.status_code == 200
    body = resp.get_json()
    jobs = body["jobs"]
    assert len(jobs) == 5
    # QCC 全挂时无人核实：排序退回「线下优先」这个不依赖外部数据源的主键。
    assert [j["company"] for j in jobs] == ["字节跳动", "腾讯", "华为", "美团", "阿里"]
    assert all(j["company_verified"] is False for j in jobs)
    assert body["counts"] == {"online_offline": 4, "online_only": 1}


def test_jobfair_list_verify_result_is_cached(client, monkeypatch):
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"字节跳动": ("存续", "91440300MA5DA1234X")},
        calls := [],
    )

    first = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert first.status_code == 200
    assert len(calls) == 5

    second = client.get("/v1/jobs/list", query_string={"scene": "jobfair"})
    assert second.status_code == 200
    # 第二轮全部命中缓存，不再外呼 QCC；核实结论保持一致。
    assert len(calls) == 5
    assert second.get_json()["jobs"][0]["company"] == "字节跳动"
    assert second.get_json()["jobs"][0]["company_verified"] is True


# ---------------------------------------------------------------- 招聘会匹配


def test_match_scene_jobfair_prioritizes_verified_on_site(client, monkeypatch):
    _, headers = _register(client, "match-fair@test.com")
    _grant_core(client, headers)
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"字节跳动": ("存续", "91440300MA5DA1234X")},
        calls := [],
    )

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={
            "resume_text": "前端开发 React Vue 三年经验",
            "scene": "jobfair",
        },
    )
    assert resp.status_code == 200, resp.get_json()
    matches = resp.get_json()["matches"]
    assert len(matches) == 5

    # 已核实且线下参会的企业排最前，并带现场优先标注；分数不被改写。
    assert matches[0]["company"] == "字节跳动"
    assert matches[0]["company_verified"] is True
    assert matches[0]["on_site"] is True
    assert matches[0]["on_site_priority"] is True
    assert "overall" in matches[0]["scores"]

    for m in matches[1:]:
        assert m["on_site_priority"] is False


def test_match_scene_ignored_when_switch_off(client, monkeypatch):
    client.application.config["JOBFAIR_ENABLED"] = False
    _, headers = _register(client, "match-off@test.com")
    _grant_core(client, headers)
    _seed_companies(client)
    _mock_qcc(
        monkeypatch,
        {"字节跳动": ("存续", "91440300MA5DA1234X")},
        calls := [],
    )

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={
            "resume_text": "前端开发 React Vue 三年经验",
            "scene": "jobfair",
        },
    )
    assert resp.status_code == 200, resp.get_json()
    matches = resp.get_json()["matches"]
    assert matches
    for m in matches:
        assert "company_verified" not in m
        assert "on_site_priority" not in m
    assert calls == []
