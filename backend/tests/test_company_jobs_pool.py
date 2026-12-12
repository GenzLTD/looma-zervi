"""企业→岗位联动：岗位池超过 50 条时仍要按企业名查到（回归）。

106 实测背景：库内 3416 条岗位 / 929 家企业且 100% 有岗位，但 company_jobs
复用 _get_persisted_jobs() 的默认 limit=50，再在内存里按企业名过滤，导致
只有最近 50 条岗位对应的企业能查到岗位；列表上的 jobCount 同样只数这 50 条，
于是「列表显示 0 个岗位、点进去却有空列表」两副面孔同时出现。

本用例把目标企业的岗位放在第 60 条（created_at 最老 → 落在最新 50 条之外），
断言 company_jobs 与 companies 列表的 jobCount 都是全量口径。
"""
from __future__ import annotations

import json

from src.db.manager import DatabaseManager


def _insert_job(app, *, idx: int, company: str, created_at: str) -> None:
    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO documents
                   (title, file_path, doc_type, file_size, metadata, status, created_at)
               VALUES (?, ?, 'job', 1, ?, 'processed', ?)""",
            (
                f"{company}-岗位{idx}",
                f"/fixture/job-{idx}.md",
                json.dumps(
                    {
                        "job_id": f"job-{idx}",
                        "parsed": {
                            "id": f"job-{idx}",
                            "title": f"岗位{idx}",
                            "company": company,
                        },
                    },
                    ensure_ascii=False,
                ),
                created_at,
            ),
        )


def test_company_jobs_beyond_latest_50(app, client):
    # 大 schema 懒初始化：先打一次请求把表建出来，再直接灌 documents
    assert client.get("/v1/companies").status_code == 200

    target = "远端企业"
    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO companies
                   (id, name, booth_no, industry, city, attendance, job_count)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("c-remote", target, "Z999", "", "深圳", "online_offline", 0),
        )

    # 59 条填充岗位（created_at 较新）+ 目标企业 1 条最老 → 合计 60 条，目标落在 50 之外
    for i in range(59):
        _insert_job(app, idx=i, company=f"填充企业{i}", created_at=f"2026-12-12T10:{i:02d}:00")
    _insert_job(app, idx=99, company=target, created_at="2026-12-01T00:00:00")

    jobs = client.get("/v1/companies/c-remote/jobs")
    assert jobs.status_code == 200, jobs.get_json()
    body = jobs.get_json()
    assert body["total"] == 1, body
    assert [j["company"] for j in body["jobs"]] == [target]

    listed = client.get("/v1/companies", query_string={"q": target})
    row = listed.get_json()["companies"][0]
    assert row["jobCount"] == 1, row


def test_jobfair_list_covers_whole_pool(app, client):
    """招聘会岗位列表要覆盖整个池，不能被 _get_persisted_jobs 的默认 limit=50 截断。

    106 实测：/v1/jobs/list?scene=jobfair 的 total 恒为 50，而池里有 3416 条；
    前端于是永远只能翻到 50 条，counts 也只按 50 条统计。
    """
    assert client.get("/v1/companies").status_code == 200

    for i in range(60):
        _insert_job(app, idx=i, company=f"池内企业{i}", created_at=f"2026-12-12T10:{i:02d}:00")

    res = client.get("/v1/jobs/list", query_string={"scene": "jobfair", "page_size": 100})
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["total"] == 60, f"招聘会池应覆盖全量 60 条，实际 {body['total']}"
    assert len(body["jobs"]) == 60, len(body["jobs"])
    assert body["has_more"] is False
