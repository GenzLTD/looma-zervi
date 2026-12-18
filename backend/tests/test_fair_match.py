"""fair_match.v1.json 契约测试——撮合推荐（全库漏斗）。

契约（contracts/jobs/fair_match.v1.json）判据：
  - fair 模式（无 job_id/job_description）游客 → 401 unauthorized（先于 consent）；
  - 漏斗 funnel {hard_filtered, pre_ranked, llm_scored} 单调不增，
    total_evaluated == funnel.llm_scored；
  - rank 1..N 连续无空档（响应与 match_report_items.rank_order 双口径）；
  - 报告落库 report_type='fair_match'，可经 GET /v1/match-reports/<report_id> 回读；
  - top_n 1..20，越界 400 bad_request；
  - city 硬过滤反映在 funnel.hard_filtered；
  - 携带 job_description 时不进 fair 模式（无 funnel/report_id，旧单岗语义不变）。

LLM 全程 mock（_call_llm），不发真实调用。
"""
from __future__ import annotations

import json
import re

from src.db.manager import DatabaseManager


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": "Fair"},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user"]["id"]


def _grant(client, headers: dict) -> None:
    grant = client.post(
        "/v1/compliance/consent/grant",
        headers=headers,
        json={"scope": "jobseeker_core"},
    )
    assert grant.status_code == 200, grant.get_json()
    started = client.post("/v1/jobs/seeking/start", headers=headers)
    assert started.status_code == 200, started.get_json()


def _insert_job(app, *, job_id: str, title: str, company: str, location: str,
                description: str, created_at: str) -> None:
    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO documents
                   (title, file_path, doc_type, file_size, metadata, status, created_at)
               VALUES (?, ?, 'job', 1, ?, 'processed', ?)""",
            (
                title,
                f"/fixture/{job_id}.md",
                json.dumps(
                    {
                        "job_id": job_id,
                        "parsed": {
                            "id": job_id,
                            "title": title,
                            "company": company,
                            "location": location,
                            "salary_range": "20-35K",
                            "description": description,
                        },
                    },
                    ensure_ascii=False,
                ),
                created_at,
            ),
        )


def _seed_jobs(app, count: int = 10, location: str = "深圳") -> None:
    for i in range(count):
        _insert_job(
            app,
            job_id=f"fair-job-{i}",
            title=f"Python 后端工程师 {i}",
            company=f"撮合科技{i}",
            location=location,
            description="负责 FastAPI 微服务开发，Python/Redis/PostgreSQL",
            created_at=f"2026-12-10T10:{i:02d}:00",
        )


def _fake_llm(prompt: str, **kwargs) -> str:
    """单岗全量 / 批量打分 / gap 补全 三种 prompt 的确定性 mock。"""
    if "improvement_plan" in prompt:
        # 单岗全量 schema（_score_resume_vs_job）：返回单个对象而非数组
        return json.dumps(
            {
                "overall": 85,
                "summary": "技能高度匹配",
                "keywords": ["Python", "FastAPI"],
                "fit_bullets": ["技能重叠高"],
                "missing_skills": ["K8s"],
                "improvement_plan": "### 提升路径\n1. **K8s**（高优先）：完成集群实验",
            },
            ensure_ascii=False,
        )
    if "技能差距分析" in prompt and "### 岗位" in prompt:
        # gap 补全（enrich_gaps_batch）：按岗位数返回数组
        n = prompt.count("### 岗位")
        return json.dumps(
            [
                {
                    "gap_analysis": [
                        {
                            "skill": "K8s",
                            "current_level": "了解",
                            "required_level": "熟练",
                            "gap": "缺少生产实战",
                            "suggestion": "完成集群实验",
                            "estimated_effort": "2周",
                            "priority": "high",
                        }
                    ]
                }
                for _ in range(n)
            ],
            ensure_ascii=False,
        )
    titles = re.findall(r"职位：(.+)", prompt)
    out = []
    for i, title in enumerate(titles):
        out.append({
            "overall": 88 - i,
            "summary": "技能高度匹配",
            "keywords": ["Python", "FastAPI"],
            "fit_bullets": ["技能重叠高"],
            "missing_skills": ["K8s"],
        })
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- tests


def test_fair_guest_gets_401_before_consent(client, monkeypatch):
    """游客撮合请求 → 401 unauthorized（_fair_mode_gate 先于 consent 拦截）。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    resp = client.post("/v1/jobs/match", json={"resume_text": "Python 后端 5 年"})
    assert resp.status_code == 401, resp.get_json()
    body = resp.get_json()
    assert body["error"] == "unauthorized"


def test_fair_contract_happy_path(app, client, monkeypatch):
    """登录 + 授权 + 撮合：漏斗自洽、rank 连续、报告可回读。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, uid = _register(client, "fair-happy@test.com")
    _grant(client, headers)
    _seed_jobs(app, count=10)

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "Python 后端工程师，FastAPI/PostgreSQL 5 年", "top_n": 5},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()

    funnel = body["funnel"]
    assert funnel["hard_filtered"] == 10
    assert funnel["pre_ranked"] == 10
    assert funnel["llm_scored"] == 10
    assert funnel["hard_filtered"] >= funnel["pre_ranked"] >= funnel["llm_scored"]
    assert body["total_evaluated"] == funnel["llm_scored"]

    matches = body["matches"]
    assert len(matches) == 5
    assert [m["rank"] for m in matches] == [1, 2, 3, 4, 5]
    for m in matches:
        assert m["scores"]["overall"] > 0
        assert m["improvement_plan"], "契约必填 improvement_plan 非空"
        assert m["gap_analysis"], "gap 补全后应带差距分析"
        assert m["job_id"].startswith("fair-job-")

    # 报告回读（契约：GET /v1/match-reports/<report_id>）
    report_id = body["report_id"]
    assert report_id
    detail = client.get(f"/v1/match-reports/{report_id}", headers=headers)
    assert detail.status_code == 200, detail.get_json()
    report = detail.get_json()
    assert report["metadata"]["report_type"] == "fair_match"
    assert len(report["items"]) == 5
    assert [i["rank_order"] for i in report["items"]] == [1, 2, 3, 4, 5]

    # 归属隔离：他人读不到
    other_headers, _ = _register(client, "fair-other@test.com")
    assert client.get(f"/v1/match-reports/{report_id}", headers=other_headers).status_code == 404


def test_fair_top_n_validation(client, monkeypatch):
    """top_n 越界 / 非法 → 400 bad_request；1..20 合法。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, _ = _register(client, "fair-topn@test.com")
    _grant(client, headers)

    for bad in (25, 0, "abc"):
        resp = client.post(
            "/v1/jobs/match",
            headers=headers,
            json={"resume_text": "Python 后端", "top_n": bad},
        )
        assert resp.status_code == 400, (bad, resp.get_json())
        assert resp.get_json()["error"] == "bad_request"


def test_fair_city_hard_filter(app, client, monkeypatch):
    """city 硬过滤：funnel.hard_filtered 只计命中城市，结果全在城市内。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, _ = _register(client, "fair-city@test.com")
    _grant(client, headers)
    _seed_jobs(app, count=6, location="深圳")
    _insert_job(
        app,
        job_id="fair-job-hz",
        title="Java 后端",
        company="杭州公司",
        location="杭州",
        description="Java/Spring 微服务",
        created_at="2026-12-10T09:00:00",
    )

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "Python 后端工程师 FastAPI", "city": "深圳", "top_n": 3},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["funnel"]["hard_filtered"] == 6
    assert all("深圳" in m["location"] for m in body["matches"])

    # 过滤后为空 → 400 no_jobs + funnel 全零（契约）
    empty = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "Python 后端工程师 FastAPI", "city": "不存在市"},
    )
    assert empty.status_code == 400
    eb = empty.get_json()
    assert eb["error"] == "no_jobs"
    assert eb["funnel"]["hard_filtered"] == 0
    assert eb["total_evaluated"] == 0


def test_job_description_stays_single_job_path(app, client, monkeypatch):
    """带 job_description 的请求不进 fair 模式：无 funnel/report_id（旧语义不变）。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, _ = _register(client, "fair-adhoc@test.com")
    _grant(client, headers)

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={
            "resume_text": "Python 后端工程师",
            "job_description": "招聘 FastAPI 后端，负责微服务开发",
        },
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert "funnel" not in body
    assert "report_id" not in body
    assert len(body["matches"]) == 1
