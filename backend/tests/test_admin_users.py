"""P1 admin user management: paged list, role/tier update, audit trail."""
from __future__ import annotations


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_admin_users_list_detail_update_and_audit(client, app):
    admin_id, admin_headers = _register(client, "admin-users-admin@test.com")
    target_id, _ = _register(client, "admin-users-target@test.com")

    with app.app_context():
        db = app._db
        with db.get_conn() as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (admin_id,))

    denied = client.get("/v1/admin/users", headers=admin_headers)
    # Token still carries the pre-promotion role; admin role comes from DB on each request.
    assert denied.status_code == 200, denied.get_json()

    ordinary_id, ordinary_headers = _register(client, "admin-users-user@test.com")
    assert ordinary_id
    forbidden = client.get("/v1/admin/users", headers=ordinary_headers)
    assert forbidden.status_code == 403

    listed = client.get(
        "/v1/admin/users?q=admin-users-target&page=1&page_size=10",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.get_json()
    body = listed.get_json()
    assert body["total"] == 1
    assert body["users"][0]["id"] == target_id
    assert body["page_size"] == 10

    detail = client.get(f"/v1/admin/users/{target_id}", headers=admin_headers)
    assert detail.status_code == 200, detail.get_json()
    assert detail.get_json()["tier"] == "free"

    updated = client.patch(
        f"/v1/admin/users/{target_id}",
        json={"tier": "pro"},
        headers=admin_headers,
    )
    assert updated.status_code == 200, updated.get_json()
    assert updated.get_json()["after"]["tier"] == "pro"

    again = client.get(f"/v1/admin/users/{target_id}", headers=admin_headers)
    assert again.get_json()["tier"] == "pro"

    audit = client.get(
        f"/v1/admin/audit-log?action=admin_user_update&resource_id={target_id}",
        headers=admin_headers,
    )
    assert audit.status_code == 200, audit.get_json()
    logs = audit.get_json()["logs"]
    assert logs
    assert logs[0]["actor"] == admin_id
    assert logs[0]["metadata"]["after"]["tier"] == "pro"

    # Make this the only active admin before testing the last-admin guard
    # (dev/testing fixtures may seed another beta admin).
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute(
                "UPDATE users SET role = 'user' WHERE role = 'admin' AND id != ?",
                (admin_id,),
            )

    last_admin = client.patch(
        f"/v1/admin/users/{admin_id}",
        json={"role": "user"},
        headers=admin_headers,
    )
    assert last_admin.status_code == 409, last_admin.get_json()
