"""P1 admin support ticket desk: queue, replies, SLA and audit trail."""
from __future__ import annotations


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _admin_headers(client, app, email: str):
    admin_id, headers = _register(client, email)
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (admin_id,))
    return admin_id, headers


def _create(client, headers, **overrides):
    payload = {
        "subject": "无法登录账号",
        "body": "点击登录按钮后一直提示验证码错误。",
        "category": "account",
        "priority": "high",
    }
    payload.update(overrides)
    return client.post("/v1/admin/support/tickets", json=payload, headers=headers)


def test_ticket_create_list_detail_and_summary(client, app):
    admin_id, headers = _admin_headers(client, app, "support-admin@test.com")
    user_id, _ = _register(client, "support-user@test.com")

    created = _create(client, headers, user_id=user_id)
    assert created.status_code == 201, created.get_json()
    ticket = created.get_json()["ticket"]
    assert ticket["ticket_no"].startswith("TK-")
    assert ticket["status"] == "open"
    assert ticket["priority"] == "high"
    assert ticket["sla_due_at"]
    assert ticket["user_email"] == "support-user@test.com"
    assert len(ticket["messages"]) == 1
    assert ticket["messages"][0]["body"].startswith("点击登录")

    listed = client.get(
        "/v1/admin/support/tickets?status=open&priority=high&q=TK-",
        headers=headers,
    )
    assert listed.status_code == 200, listed.get_json()
    body = listed.get_json()
    assert body["total"] == 1
    assert body["tickets"][0]["id"] == ticket["id"]

    detail = client.get(f"/v1/admin/support/tickets/{ticket['id']}", headers=headers)
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["message_count"] == 1

    summary = client.get("/v1/admin/support/summary", headers=headers)
    assert summary.status_code == 200, summary.get_json()
    assert summary.get_json()["by_status"]["open"] == 1
    assert summary.get_json()["by_priority"]["high"] == 1
    assert summary.get_json()["unassigned"] == 1

    audit = client.get(
        f"/v1/admin/audit-log?action=admin_ticket_create&resource_id={ticket['id']}",
        headers=headers,
    )
    assert audit.status_code == 200, audit.get_json()
    assert audit.get_json()["logs"][0]["actor"] == admin_id


def test_reply_and_status_transitions_are_audited(client, app):
    _, headers = _admin_headers(client, app, "support-flow-admin@test.com")

    ticket = _create(client, headers, priority="urgent").get_json()["ticket"]
    ticket_id = ticket["id"]

    # Internal note must NOT count as the SLA first response.
    internal = client.post(
        f"/v1/admin/support/tickets/{ticket_id}/reply",
        json={"body": "内部：先查验证码服务日志", "is_internal": True},
        headers=headers,
    )
    assert internal.status_code == 201, internal.get_json()
    after_internal = internal.get_json()["ticket"]
    assert after_internal["first_response_at"] is None
    assert after_internal["messages"][-1]["is_internal"] == 1

    # Public reply stamps first_response_at; status stays explicit.
    public = client.post(
        f"/v1/admin/support/tickets/{ticket_id}/reply",
        json={"body": "您好，我们已定位到问题，正在修复。"},
        headers=headers,
    )
    assert public.status_code == 201, public.get_json()
    after_public = public.get_json()["ticket"]
    assert after_public["first_response_at"]
    assert after_public["status"] == "open"
    assert len(after_public["messages"]) == 3

    updated = client.patch(
        f"/v1/admin/support/tickets/{ticket_id}",
        json={"status": "resolved", "assignee_id": None},
        headers=headers,
    )
    assert updated.status_code == 200, updated.get_json()
    resolved = updated.get_json()["ticket"]
    assert resolved["status"] == "resolved"
    assert resolved["resolved_at"]

    closed = client.patch(
        f"/v1/admin/support/tickets/{ticket_id}",
        json={"status": "closed"},
        headers=headers,
    )
    assert closed.get_json()["ticket"]["closed_at"]

    actions = {
        row["action"]
        for row in client.get(
            f"/v1/admin/audit-log?resource_id={ticket_id}&limit=50", headers=headers
        ).get_json()["logs"]
    }
    assert {"admin_ticket_create", "admin_ticket_reply", "admin_ticket_update"} <= actions


def test_ticket_validation_and_admin_gate(client, app):
    _, admin_headers = _admin_headers(client, app, "support-gate-admin@test.com")
    _, user_headers = _register(client, "support-gate-user@test.com")

    assert client.get("/v1/admin/support/tickets", headers=user_headers).status_code == 403
    assert client.get("/v1/admin/support/summary", headers=user_headers).status_code == 403

    bad = _create(client, admin_headers, subject="", priority="normal")
    assert bad.status_code == 400, bad.get_json()

    bad_priority = _create(client, admin_headers, priority="impossible")
    assert bad_priority.status_code == 400, bad_priority.get_json()

    ticket = _create(client, admin_headers).get_json()["ticket"]
    bad_update = client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "not-a-status"},
        headers=admin_headers,
    )
    assert bad_update.status_code == 400, bad_update.get_json()

    bad_reply = client.post(
        f"/v1/admin/support/tickets/{ticket['id']}/reply",
        json={"body": "  "},
        headers=admin_headers,
    )
    assert bad_reply.status_code == 400, bad_reply.get_json()

    missing = client.get("/v1/admin/support/tickets/does-not-exist", headers=admin_headers)
    assert missing.status_code == 404
