"""会前适配评估（fit）：简历/技能画像 vs 本场登记企业 + 已发布 JD。

分层定位（spec/jobfair-ui-alignment 之后的招聘会决策层）：
- fit 是「决策层」：回答值不值得关注这场，与预约（关注层）无关；
- 企业按场登记（jobfair_event_companies），不污染 companies 主表；
- 本地词元重合打分（拉丁词 + 中文二元组），不走 LLM、不耗配额；
- 阶段性结论不报错：无企业 no_exhibitors、无岗位 jobs_pending；
- fit 不要求 event 会员身份（评估先于报名），要求登录 + jobseeker_core。
"""
from __future__ import annotations

import os
import sqlite3


# ---------------------------------------------------------------- helpers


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


def _seed_companies(client) -> None:
    _, headers = _register(client, "company-seeder@test.com")
    seed = client.post("/v1/companies/seed-demo", headers=headers)
    assert seed.status_code == 201, seed.get_json()
    assert seed.get_json()["inserted"] == 7


def _open_event(client, organizer_headers: dict, name: str = "测试招聘会") -> str:
    resp = client.post("/v1/jobfair/events", headers=organizer_headers, json={"name": name})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["event"]["id"]


def _company_ids(client, names: list[str]) -> list[str]:
    resp = client.get("/v1/companies")
    assert resp.status_code == 200, resp.get_json()
    by_name = {c["name"]: c["id"] for c in resp.get_json()["companies"]}
    return [by_name[n] for n in names]


def _seed_event_jobs(client, headers: dict) -> None:
    """发布本场 JD：企业名须命中已登记企业（字节跳动 / 腾讯）。"""
    resp = client.post(
        "/v1/jobs/seed-demo",
        headers=headers,
        json={
            "jobs": [
                {
                    "id": "FIT-J1",
                    "title": "前端开发工程师",
                    "company": "字节跳动",
                    "description": "负责 React TypeScript 前端组件开发",
                },
                {
                    "id": "FIT-J2",
                    "title": "前端工程师（Vue方向）",
                    "company": "腾讯",
                    "description": "Vue JavaScript 组件开发 需要三年经验",
                },
                {
                    "id": "FIT-J3",
                    "title": "后端开发工程师",
                    "company": "字节跳动",
                    "description": "Python Flask 接口开发与运维",
                },
            ]
        },
    )
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["total_created"] == 3


# ---------------------------------------------------------------- 前置校验


def test_fit_requires_login(client):
    resp = client.post("/v1/jobfair/events/some-event/fit", json={})
    assert resp.status_code == 401


def test_fit_requires_consent(client):
    _seed_companies(client)
    _, headers = _register(client, "fit-noconsent@test.com")
    resp = client.post("/v1/jobfair/events/some-event/fit", headers=headers, json={})
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "consent_required"


def test_fit_unknown_event_404(client):
    _, headers = _register(client, "fit-unknown@test.com")
    _grant_core(client, headers)
    resp = client.post("/v1/jobfair/events/no-such-event/fit", headers=headers, json={})
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"


def test_fit_closed_event_403(client):
    _, org_headers = _register(client, "fit-closed-org@test.com")
    event_id = _open_event(client, org_headers, "已结束招聘会")
    conn = sqlite3.connect(os.environ["DATABASE_PATH"])
    conn.execute("UPDATE jobfair_events SET status='closed' WHERE id=?", (event_id,))
    conn.commit()
    conn.close()

    _, headers = _register(client, "fit-closed-seeker@test.com")
    _grant_core(client, headers)
    resp = client.post(f"/v1/jobfair/events/{event_id}/fit", headers=headers, json={})
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "forbidden"


# ---------------------------------------------------------------- 企业按场登记


def test_attach_companies_requires_organizer(client):
    _seed_companies(client)
    _, org_headers = _register(client, "attach-org@test.com")
    event_id = _open_event(client, org_headers)

    _, seeker_headers = _register(client, "attach-seeker@test.com")
    resp = client.post(
        f"/v1/jobfair/events/{event_id}/companies",
        headers=seeker_headers,
        json={"company_ids": _company_ids(client, ["字节跳动"])},
    )
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "forbidden"


def test_attach_companies_unknown_company_404(client):
    _seed_companies(client)
    _, org_headers = _register(client, "attach-missing@test.com")
    event_id = _open_event(client, org_headers)
    resp = client.post(
        f"/v1/jobfair/events/{event_id}/companies",
        headers=org_headers,
        json={"company_id": "no-such-company"},
    )
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"


def test_attach_companies_idempotent(client):
    _seed_companies(client)
    _, org_headers = _register(client, "attach-idem@test.com")
    event_id = _open_event(client, org_headers)
    ids = _company_ids(client, ["字节跳动", "腾讯"])

    first = client.post(
        f"/v1/jobfair/events/{event_id}/companies", headers=org_headers, json={"company_ids": ids}
    )
    assert first.status_code == 200, first.get_json()
    assert first.get_json() == {"event_id": event_id, "requested": 2, "attached": 2}

    second = client.post(
        f"/v1/jobfair/events/{event_id}/companies", headers=org_headers, json={"company_ids": ids}
    )
    assert second.status_code == 200
    assert second.get_json()["attached"] == 0


# ---------------------------------------------------------------- 阶段性结论


def test_fit_no_exhibitors(client):
    _seed_companies(client)
    _, org_headers = _register(client, "fit-empty-org@test.com")
    event_id = _open_event(client, org_headers)

    # 求职者不是本场会员也可以评估（评估先于报名）。
    _, headers = _register(client, "fit-empty-seeker@test.com")
    _grant_core(client, headers)
    resp = client.post(f"/v1/jobfair/events/{event_id}/fit", headers=headers, json={})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["verdict"] == "no_exhibitors"
    assert body["companies_registered"] == 0
    assert body["jobs_published"] == 0


def test_fit_jobs_pending(client):
    _seed_companies(client)
    _, org_headers = _register(client, "fit-pending-org@test.com")
    event_id = _open_event(client, org_headers)
    attach = client.post(
        f"/v1/jobfair/events/{event_id}/companies",
        headers=org_headers,
        json={"company_ids": _company_ids(client, ["字节跳动", "腾讯"])},
    )
    assert attach.status_code == 200, attach.get_json()

    _, headers = _register(client, "fit-pending-seeker@test.com")
    _grant_core(client, headers)
    resp = client.post(f"/v1/jobfair/events/{event_id}/fit", headers=headers, json={})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["verdict"] == "jobs_pending"
    assert body["companies_registered"] == 2
    assert body["jobs_published"] == 0
    # 字节跳动与腾讯同属互联网行业。
    assert body["industries"] == [{"industry": "互联网", "count": 2}]
    assert "岗位尚未发布" in body["message"]


# ---------------------------------------------------------------- 完整评估


def _setup_event_with_jobs(client, seeker_email: str):
    """开场 → 登记 2 家企业 → 发布 3 个 JD；返回 (seeker_headers, event_id)。"""
    _seed_companies(client)
    _, org_headers = _register(client, "fit-full-org@test.com")
    event_id = _open_event(client, org_headers)
    attach = client.post(
        f"/v1/jobfair/events/{event_id}/companies",
        headers=org_headers,
        json={"company_ids": _company_ids(client, ["字节跳动", "腾讯"])},
    )
    assert attach.status_code == 200, attach.get_json()
    _seed_event_jobs(client, org_headers)

    _, headers = _register(client, seeker_email)
    _grant_core(client, headers)
    return headers, event_id


def test_fit_recommended_with_explicit_resume(client):
    headers, event_id = _setup_event_with_jobs(client, "fit-full-seeker@test.com")

    resp = client.post(
        f"/v1/jobfair/events/{event_id}/fit",
        headers=headers,
        json={"resume_text": "前端开发工程师，五年经验，负责 React TypeScript 前端组件开发，熟悉 Vue JavaScript"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["verdict"] == "recommended"
    assert body["resume_source"] == "provided"
    assert body["companies_registered"] == 2
    assert body["jobs_published"] == 3
    assert body["skill_overlap_pct"] >= 60
    assert body["matched_keywords"]
    assert "建议关注" in body["message"]

    top = body["top_jobs"]
    assert len(top) == 3
    assert top[0]["job_id"] == "FIT-J1"
    assert top[0]["company"] == "字节跳动"
    assert top[0]["overlap_pct"] >= 60
    # 重合度降序。
    pcts = [j["overlap_pct"] for j in top]
    assert pcts == sorted(pcts, reverse=True)


def test_fit_online_resume_fallback(client):
    headers, event_id = _setup_event_with_jobs(client, "fit-online-seeker@test.com")

    doc = {
        "basics": {"name": "张三", "city": "深圳"},
        "summary": "五年前端开发，熟练 React TypeScript 与组件开发",
        "workExperiences": [{"company": "某互联网公司", "role": "前端工程师", "content": "负责组件库建设"}],
    }
    saved = client.put("/v1/resume/online", headers=headers, json={"doc": doc})
    assert saved.status_code == 200, saved.get_json()

    resp = client.post(f"/v1/jobfair/events/{event_id}/fit", headers=headers, json={})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["resume_source"] == "online"
    assert body["verdict"] == "recommended"
    assert body["skill_overlap_pct"] >= 60


def test_fit_empty_resume_422(client):
    headers, event_id = _setup_event_with_jobs(client, "fit-bare-seeker@test.com")

    resp = client.post(f"/v1/jobfair/events/{event_id}/fit", headers=headers, json={})
    assert resp.status_code == 422, resp.get_json()
    assert resp.get_json()["error"] == "empty_resume"


def test_fit_low_overlap(client):
    headers, event_id = _setup_event_with_jobs(client, "fit-low-seeker@test.com")

    resp = client.post(
        f"/v1/jobfair/events/{event_id}/fit",
        headers=headers,
        json={"resume_text": "行政专员，负责办公用品采购与会议安排，档案管理"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["verdict"] == "low_fit"
    assert body["skill_overlap_pct"] < 30
