"""求职会话：打开才匹配，离开就停。推荐不读简历、不写投递。"""
from __future__ import annotations

import json

from src.api.seeking import rank_jobs
from src.db.manager import DatabaseManager


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": "Seek"},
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


def test_rank_ignores_resume_when_no_jd_signal():
    jobs = [
        {"id": "a", "title": "后端开发工程师", "company": "南粤", "description": "Rust"},
        {"id": "b", "title": "会计", "company": "财务所", "description": "报表"},
    ]
    assert rank_jobs(jobs, "", 10) == []
    ranked = rank_jobs(jobs, "后端开发", 10)
    assert [job["id"] for job in ranked] == ["a"]


def test_package_grant_does_not_authorize_apply(client):
    headers, _ = _register(client, "seek-apply@test.com")
    _grant(client, headers)
    status = client.get("/v1/compliance/consent/status", headers=headers)
    assert status.status_code == 200, status.get_json()
    body = status.get_json()["status"]
    assert body["jobseeker_core"] is True
    assert body["application_submit"] is False

    explicit = client.post(
        "/v1/compliance/consent/grant",
        headers=headers,
        json={"scope": "application_submit"},
    )
    assert explicit.status_code == 200, explicit.get_json()
    again = client.get("/v1/compliance/consent/status", headers=headers)
    assert again.get_json()["status"]["application_submit"] is True


def test_silent_period_blocks_match_and_recommend_even_with_consent(client, app):
    headers, user_id = _register(client, "seek-silent@test.com")
    _grant(client, headers)

    blocked = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "Python 后端工程师，FastAPI 5 年"},
    )
    assert blocked.status_code == 403, blocked.get_json()
    assert blocked.get_json()["error"] == "seeking_inactive"

    rec_blocked = client.get("/v1/jobs/recommend", headers=headers)
    assert rec_blocked.status_code == 403, rec_blocked.get_json()
    assert rec_blocked.get_json()["error"] == "seeking_inactive"

    started = client.post("/v1/jobs/seeking/start", headers=headers)
    assert started.status_code == 200, started.get_json()
    assert started.get_json()["active"] is True

    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO documents
                   (title, file_path, doc_type, file_size, metadata, status, created_at)
               VALUES (?, ?, 'job', 1, ?, 'processed', ?)""",
            (
                "后端开发工程师",
                "/fixture/seek-job.md",
                json.dumps(
                    {
                        "job_id": "seek-job-1",
                        "parsed": {
                            "id": "seek-job-1",
                            "title": "后端开发工程师",
                            "company": "南粤",
                            "description": "负责后端开发",
                        },
                    },
                    ensure_ascii=False,
                ),
                "2026-12-18T10:00:00",
            ),
        )
        conn.execute(
            """INSERT INTO timeline_events
                   (id, user_id, event_kind, occurred_at, source_system, title, summary, status)
               VALUES (?, ?, 'interaction_log', ?, 'test', ?, ?, 'active')""",
            (
                "evt-seek-1",
                user_id,
                "2026-12-18T10:01:00",
                "看过后端开发",
                "JD 需求是后端开发",
            ),
        )

    rec = client.get("/v1/jobs/recommend", headers=headers)
    assert rec.status_code == 200, rec.get_json()
    rec_body = rec.get_json()
    assert rec_body["session"] == "active"
    assert rec_body["total"] >= 1
    assert rec_body["jobs"][0]["id"] == "seek-job-1"

    with db.get_conn() as conn:
        apps = conn.execute("SELECT COUNT(*) AS n FROM applications").fetchone()
    assert apps["n"] == 0

    stopped = client.post("/v1/jobs/seeking/stop", headers=headers)
    assert stopped.status_code == 200, stopped.get_json()
    assert stopped.get_json()["active"] is False

    after = client.post(
        "/v1/jobs/match",
        headers=headers,
        json={"resume_text": "Python 后端工程师，FastAPI 5 年"},
    )
    assert after.status_code == 403, after.get_json()
    assert after.get_json()["error"] == "seeking_inactive"

    rec_after = client.get("/v1/jobs/recommend", headers=headers)
    assert rec_after.status_code == 403
    assert rec_after.get_json()["error"] == "seeking_inactive"


def _job(conn, job_id: str, title: str, company: str) -> None:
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
                    "parsed": {"id": job_id, "title": title, "company": company, "description": title},
                },
                ensure_ascii=False,
            ),
            "2026-12-18T10:00:00",
        ),
    )


def test_event_window_is_explicit_and_limits_recommendations(client, app):
    headers, user_id = _register(client, "seek-window@test.com")
    _grant(client, headers)
    outsider, _ = _register(client, "seek-outsider@test.com")
    _grant(client, outsider)

    # 窗口必须相对"今天"构造：此前硬编码 2026-09-01~2026-12-31，2027-01-01 起
    # 窗口过期，测试从此永久红（日期定时炸弹）。
    from datetime import date, timedelta

    _in_start = (date.today() - timedelta(days=30)).isoformat()
    _in_end = (date.today() + timedelta(days=30)).isoformat()

    db = DatabaseManager(app.config["DATABASE_PATH"])
    with db.get_conn() as conn:
        conn.execute("INSERT INTO companies (id, name) VALUES ('co-fair', '南粤')")
        conn.execute("INSERT INTO companies (id, name) VALUES ('co-other', '财务所')")
        conn.execute(
            f"""INSERT INTO jobfair_events (id, name, status, starts_at, ends_at)
               VALUES ('fair-open', '2026秋招', 'open', '{_in_start}', '{_in_end}')"""
        )
        conn.execute(
            """INSERT INTO jobfair_events (id, name, status, starts_at, ends_at)
               VALUES ('fair-later', '2099春招', 'open', '2099-03-01', '2099-05-31')"""
        )
        conn.execute(
            """INSERT INTO jobfair_events (id, name, status)
               VALUES ('fair-closed', '已结束场', 'closed')"""
        )
        conn.execute(
            """INSERT INTO jobfair_event_members (id, event_id, user_id, role)
               VALUES ('mem-open', 'fair-open', ?, 'jobseeker')""",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO jobfair_event_members (id, event_id, user_id, role)
               VALUES ('mem-later', 'fair-later', ?, 'jobseeker')""",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO jobfair_event_companies (id, event_id, company_id)
               VALUES ('link-fair', 'fair-open', 'co-fair')"""
        )
        _job(conn, "fair-job", "后端开发工程师", "南粤")
        _job(conn, "other-job", "后端开发工程师", "财务所")
        conn.execute(
            """INSERT INTO timeline_events
                   (id, user_id, event_kind, occurred_at, source_system, title, summary, status)
               VALUES ('evt-window', ?, 'interaction_log', '2026-12-18T10:01:00', 'test', '后端开发', 'JD 需求是后端开发', 'active')""",
            (user_id,),
        )

    windows = client.get("/v1/jobs/seeking/windows", headers=headers)
    assert windows.status_code == 200, windows.get_json()
    names = [item["name"] for item in windows.get_json()["windows"]]
    assert names[0] == "个人求职期"
    assert "2026秋招" in names
    assert "2099春招" not in names
    assert "已结束场" not in names

    later = client.post("/v1/jobs/seeking/start", headers=headers, json={"event_id": "fair-later"})
    assert later.status_code == 403, later.get_json()
    assert later.get_json()["error"] == "event_closed"

    closed = client.post("/v1/jobs/seeking/start", headers=headers, json={"event_id": "fair-closed"})
    assert closed.status_code == 403
    assert closed.get_json()["error"] == "event_closed"

    stranger = client.post("/v1/jobs/seeking/start", headers=outsider, json={"event_id": "fair-open"})
    assert stranger.status_code == 403
    assert stranger.get_json()["error"] == "not_member"

    started = client.post("/v1/jobs/seeking/start", headers=headers, json={"event_id": "fair-open"})
    assert started.status_code == 200, started.get_json()
    assert started.get_json()["window"] == "event"
    assert started.get_json()["event_id"] == "fair-open"

    rec = client.get("/v1/jobs/recommend", headers=headers)
    assert rec.status_code == 200, rec.get_json()
    assert [job["id"] for job in rec.get_json()["jobs"]] == ["fair-job"]
