"""管理看板要读现用表，并把采集覆盖交给管理员。"""
from __future__ import annotations


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_admin_stats_count_live_tables(client, app):
    user_id, headers = _register(client, "admin-stats@test.com")
    with app.app_context():
        db = app._db
        with db.get_conn() as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
            conn.execute(
                """INSERT INTO documents (title, file_path, doc_type, status, metadata, created_at)
                   VALUES ('实施工程师', 'stats-job.md', 'job', 'processed', '{}', datetime('now'))"""
            )
            conn.execute(
                """INSERT INTO documents (title, file_path, doc_type, status, metadata, created_at)
                   VALUES ('一份简历', 'stats-resume.md', 'resume', 'processed', '{}', datetime('now'))"""
            )
            conn.execute(
                """INSERT INTO match_reports (id, user_id, title, status)
                   VALUES ('report-live', ?, '匹配', 'completed')""",
                (user_id,),
            )
            conn.execute(
                """INSERT INTO match_reports (id, user_id, title, status)
                   VALUES ('report-gone', ?, '已删', 'deleted')""",
                (user_id,),
            )
            conn.execute(
                """INSERT INTO query_logs (query_text, provider, created_at)
                   VALUES ('看板不应回传这句', 'deepseek', datetime('now'))"""
            )

    denied_id, denied_headers = _register(client, "admin-stats-user@test.com")
    assert denied_id
    denied = client.get("/v1/admin/stats", headers=denied_headers)
    assert denied.status_code == 403

    resp = client.get("/v1/admin/stats", headers=headers)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    activity = body["activity"]
    assert activity["total_jobs"] >= 1
    assert activity["total_resumes"] >= 1
    assert activity["total_matches"] >= 1
    assert activity["total_queries"] >= 1
    assert "看板不应回传这句" not in str(body)
    jobs = next(row for row in body["collection"] if row["key"] == "jobs")
    assert jobs["count"] == activity["total_jobs"]
    assert jobs["ready"] is True
    assert len(activity["dau_trend"]) == 7

    health = client.get("/v1/admin/health", headers=headers)
    assert health.status_code == 200, health.get_json()
    llm = health.get_json()["llm"]
    assert llm["provider"]
    assert llm["provider"] != "unknown"
    assert "configured" in llm
