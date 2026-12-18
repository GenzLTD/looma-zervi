"""tspace 管理台域名只放行管理员。其他 Host 不受影响。"""
from __future__ import annotations

HOST = {"Host": "tspace.genz.ltd"}


def _register(client, email, host=None):
    return client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
        headers=host,
    )


def test_console_host_rejects_register_and_ordinary_login(client, app):
    created = _register(client, "console-visitor@test.com")
    assert created.status_code == 201, created.get_json()

    blocked = _register(client, "console-new@test.com", HOST)
    assert blocked.status_code == 403
    assert blocked.get_json()["message"] == "这个站点不开放注册"

    visitor = client.post(
        "/v1/auth/login",
        json={"email": "console-visitor@test.com", "password": "password123"},
        headers=HOST,
    )
    assert visitor.status_code == 403, visitor.get_json()
    assert "access_token" not in visitor.get_json()

    user_id = created.get_json()["user"]["id"]
    with app.app_context():
        with app._db.get_conn() as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))

    admin = client.post(
        "/v1/auth/login",
        json={"email": "console-visitor@test.com", "password": "password123"},
        headers=HOST,
    )
    assert admin.status_code == 200, admin.get_json()
    token = admin.get_json()["access_token"]
    stats = client.get(
        "/v1/admin/stats",
        headers={**HOST, "Authorization": f"Bearer {token}"},
    )
    assert stats.status_code == 200, stats.get_json()


def test_ordinary_token_cannot_use_console_host(client):
    created = _register(client, "console-user@test.com")
    assert created.status_code == 201
    token = created.get_json()["access_token"]

    denied = client.get(
        "/v1/auth/profile",
        headers={**HOST, "Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 403
    assert denied.get_json()["message"] == "这个站点只对管理员开放"

    still_open = client.get(
        "/v1/auth/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert still_open.status_code == 200
