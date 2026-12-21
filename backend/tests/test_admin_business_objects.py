"""P1 admin business objects: read-only company/job/fair/application views."""
from __future__ import annotations


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_admin_business_objects_read_only(client, app):
    admin_id, headers = _register(client, "admin-business@test.com")
    seeker_id, _ = _register(client, "admin-business-seeker@test.com")

    with app.app_context():
        db = app._db
        with db.get_conn() as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (admin_id,))
            conn.execute(
                """INSERT INTO companies (id, name, industry, city, booth_no, attendance)
                   VALUES ('co-1', '星海科技', 'AI', '深圳', 'A01', 'confirmed')"""
            )
            conn.execute(
                """INSERT INTO job_posts (id, user_id, title, company, status)
                   VALUES ('job-1', ?, 'AI 产品经理', '星海科技', 'published')""",
                (admin_id,),
            )
            conn.execute(
                """INSERT INTO jobfair_events (id, name, status)
                   VALUES ('fair-1', '春季招聘会', 'open')"""
            )
            conn.execute(
                """INSERT INTO jobfair_event_companies (id, event_id, company_id)
                   VALUES ('ec-1', 'fair-1', 'co-1')"""
            )
            conn.execute(
                """INSERT INTO applications
                   (id, seeker_user_id, resume_id, job_id, enterprise_id, status, created_at, updated_at)
                   VALUES ('app-1', ?, 'resume-1', 'job-1', '', 'submitted',
                           datetime('now'), datetime('now'))""",
                (seeker_id,),
            )

    companies = client.get("/v1/admin/companies?q=星海", headers=headers)
    assert companies.status_code == 200, companies.get_json()
    assert companies.get_json()["total"] == 1
    assert companies.get_json()["companies"][0]["id"] == "co-1"

    jobs = client.get("/v1/admin/jobs?status=published", headers=headers)
    assert jobs.status_code == 200, jobs.get_json()
    assert jobs.get_json()["total"] == 1

    fairs = client.get("/v1/admin/fairs", headers=headers)
    assert fairs.status_code == 200, fairs.get_json()
    fair_row = fairs.get_json()["fairs"][0]
    assert fair_row["company_count"] == 1

    applications = client.get("/v1/admin/applications?status=submitted", headers=headers)
    assert applications.status_code == 200, applications.get_json()
    app_row = applications.get_json()["applications"][0]
    assert app_row["job_title"] == "AI 产品经理"
    assert app_row["seeker_email"] == "admin-business-seeker@test.com"

    detail = client.get("/v1/admin/fairs/fair-1", headers=headers)
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["companies"][0]["name"] == "星海科技"

    app_detail = client.get("/v1/admin/applications/app-1", headers=headers)
    assert app_detail.status_code == 200, app_detail.get_json()
    assert app_detail.get_json()["status"] == "submitted"

    # No write routes are registered.
    assert client.patch("/v1/admin/companies/co-1", json={"name": "x"}, headers=headers).status_code == 405
