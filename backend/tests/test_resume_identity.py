"""resume_identity.v1.json 契约测试——external_id 稳定引用与幂等入库（P1 决议 A）。

契约判据：
  - external_id = sha256_hex(owner_id + "\\n" + markdown.strip())，与 zervi-rust content_fp 公式一致；
  - 同一 (owner, markdown) 重复 ingest/upload → 同一 resume_id、duplicate=true、行数不增；
  - 不同 owner 同 markdown → 不同 external_id、互不可见；
  - match / application 接受 resume_external_id 解析（优先级 resume_text > resume_id > resume_external_id）；
  - 未命中 → 404 not_found 信封。

LLM 全程 mock（_call_llm / run_document_analysis），不发真实调用。
"""
from __future__ import annotations

import hashlib
import io
import json
import re

from src.db.manager import DatabaseManager


MARKDOWN = "# 简历\n\nPython 后端工程师，5 年经验，熟悉 FastAPI/Django/PostgreSQL。"


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": "Identity"},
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


def _ingest(client, headers: dict, markdown: str = MARKDOWN, extracted: dict | None = None):
    payload = {"markdown": markdown, "filename": "identity_cv.txt"}
    if extracted is not None:
        payload["extracted"] = extracted
    return client.post("/v1/resume/ingest", headers=headers, json=payload)


def _insert_job(app, *, job_id: str, title: str = "Python 后端", created_at: str = "2026-12-10T10:00:00") -> None:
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
                            "company": "身份科技",
                            "location": "深圳",
                            "salary_range": "20-35K",
                            "description": "负责 FastAPI 微服务开发，Python/Redis/PostgreSQL",
                        },
                    },
                    ensure_ascii=False,
                ),
                created_at,
            ),
        )


def _fake_llm(prompt: str, **kwargs) -> str:
    if "improvement_plan" in prompt:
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
    out = [
        {
            "overall": 88 - i,
            "summary": "技能高度匹配",
            "keywords": ["Python", "FastAPI"],
            "fit_bullets": ["技能重叠高"],
            "missing_skills": ["K8s"],
        }
        for i, _ in enumerate(titles)
    ]
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- tests


def test_ingest_idempotent_and_external_id_formula(client, app):
    """同 (owner, markdown) 重复 ingest → 同 id、duplicate=true、行数不增；公式可复现。"""
    headers, user_id = _register(client, "identity-ingest@test.com")
    _grant(client, headers)

    first = _ingest(client, headers, extracted={"skills": ["Python"]})
    assert first.status_code == 200, first.get_json()
    b1 = first.get_json()
    assert b1["duplicate"] is False
    assert b1["status"] == "processed"
    ext = b1["external_id"]
    assert re.fullmatch(r"[0-9a-f]{64}", ext), f"external_id 应为 64 位 hex: {ext}"
    # 公式判据：sha256_hex(user_id + "\n" + markdown.strip())
    expect = hashlib.sha256((user_id + "\n" + MARKDOWN).encode("utf-8")).hexdigest()
    assert ext == expect

    second = _ingest(client, headers, extracted={"skills": ["Python"]})
    assert second.status_code == 200, second.get_json()
    b2 = second.get_json()
    assert b2["duplicate"] is True
    assert b2["resume_id"] == b1["resume_id"]
    assert b2["external_id"] == ext
    assert b2["status"] == "processed"

    # 行数不增（幂等判据）
    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT COUNT(*) AS n FROM documents
               WHERE doc_type = 'resume'
                 AND json_extract(metadata, '$.user_id') = ?""",
            (user_id,),
        ).fetchone()
    assert rows["n"] == 1

    # list 带回 external_id
    listed = client.get("/v1/resume/list", headers=headers)
    assert listed.status_code == 200
    resumes = listed.get_json()["resumes"]
    mine = [r for r in resumes if r["id"] == b1["resume_id"]]
    assert mine and mine[0]["external_id"] == ext


def test_ingest_owner_salting(client, app):
    """不同 owner 同 markdown → 不同 external_id、各自独立行、互不可见。"""
    headers_a, uid_a = _register(client, "identity-salt-a@test.com")
    headers_b, uid_b = _register(client, "identity-salt-b@test.com")
    _grant(client, headers_a)
    _grant(client, headers_b)

    ra = _ingest(client, headers_a)
    rb = _ingest(client, headers_b)
    ea, eb = ra.get_json()["external_id"], rb.get_json()["external_id"]
    assert ea != eb, "owner 盐缺失：不同用户同内容应得不同 external_id"
    assert ra.get_json()["resume_id"] != rb.get_json()["resume_id"]

    listed_b = client.get("/v1/resume/list", headers=headers_b).get_json()["resumes"]
    ids_b = {r["id"] for r in listed_b}
    assert ra.get_json()["resume_id"] not in ids_b, "A 的简历不应出现在 B 的列表"


def test_upload_idempotent(client, app, monkeypatch):
    """同 (owner, 内容) 重复 upload → 退配额、同 resume_id、duplicate=true，不新建行。"""
    monkeypatch.setattr(
        "src.agents.document_agents.run_document_analysis",
        lambda doc_type, text: {"skills": ["Python"], "name": "身份测试"},
    )
    headers, user_id = _register(client, "identity-upload@test.com")
    _grant(client, headers)

    payload = {"file": (io.BytesIO(MARKDOWN.encode("utf-8")), "identity_cv.txt")}

    first = client.post(
        "/v1/resume/upload", data=payload, content_type="multipart/form-data", headers=headers
    )
    assert first.status_code == 200, first.get_json()
    b1 = first.get_json()
    assert b1["duplicate"] is False
    assert b1["status"] == "complete"
    assert b1["external_id"]
    rid = b1["resume_id"]

    payload2 = {"file": (io.BytesIO(MARKDOWN.encode("utf-8")), "renamed_same_content.txt")}
    second = client.post(
        "/v1/resume/upload", data=payload2, content_type="multipart/form-data", headers=headers
    )
    assert second.status_code == 200, second.get_json()
    b2 = second.get_json()
    assert b2["duplicate"] is True
    assert b2["resume_id"] == rid, "同内容不同文件名应幂等命中"
    assert b2["external_id"] == b1["external_id"]

    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT COUNT(*) AS n FROM documents
               WHERE doc_type = 'resume'
                 AND json_extract(metadata, '$.user_id') = ?""",
            (user_id,),
        ).fetchone()
    assert rows["n"] == 1


def test_match_accepts_resume_external_id(client, app, monkeypatch):
    """fair 撮合接受 resume_external_id：解析成功走通漏斗，报告 resume_id 回填内部 id。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, _ = _register(client, "identity-match@test.com")
    _grant(client, headers)
    for i in range(3):
        _insert_job(app, job_id=f"identity-job-{i}", title=f"Python 后端 {i}")

    ing = _ingest(client, headers)
    ext = ing.get_json()["external_id"]

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_external_id": ext, "top_n": 2},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["funnel"]["hard_filtered"] == 3
    assert body["funnel"]["llm_scored"] == 3
    assert len(body["matches"]) == 2
    assert [m["rank"] for m in body["matches"]] == [1, 2]
    assert body["report_id"]

    detail = client.get(f"/v1/match-reports/{body['report_id']}", headers=headers)
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["metadata"]["report_type"] == "fair_match"


def test_match_external_id_not_found(client, monkeypatch):
    """未命中 external_id → 404 not_found 信封。"""
    monkeypatch.setattr("src.agents.central_brain._call_llm", _fake_llm)
    headers, _ = _register(client, "identity-404@test.com")
    _grant(client, headers)

    resp = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_external_id": "deadbeef" + "0" * 56, "top_n": 2},
    )
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not_found"


def test_application_accepts_resume_external_id(client, app):
    """POST /v1/application 接受 resume_external_id：解析后 applications.resume_id 为内部 id。"""
    headers, _ = _register(client, "identity-apply@test.com")
    _grant(client, headers)
    _insert_job(app, job_id="identity-apply-job")

    ing = _ingest(client, headers)
    ing_body = ing.get_json()
    ext, rid = ing_body["external_id"], ing_body["resume_id"]

    apply_grant = client.post(
        "/v1/compliance/consent/grant",
        headers=headers,
        json={"scope": "application_submit"},
    )
    assert apply_grant.status_code == 200, apply_grant.get_json()
    resp = client.post(
        "/v1/application",
        headers=headers,
        json={"resume_external_id": ext, "job_id": "identity-apply-job"},
    )
    assert resp.status_code == 201, resp.get_json()
    application = resp.get_json()["application"]
    assert application["resume_id"] == rid
