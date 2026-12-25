"""诗词主题修复 + 活动征集接口测试。"""
import os
import tempfile

import pytest

from src.utils.poetry_themes import POETRY_THEMES


@pytest.fixture
def app():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["DATABASE_PATH"] = tmp.name
    os.environ["JWT_SECRET"] = "test-jwt-secret-for-local-testing-only-2026"
    os.environ["SECRET_KEY"] = "test-flask-secret"
    from src.app import create_app

    _app = create_app("testing")
    yield _app
    try:
        os.unlink(tmp.name)
    except OSError:
        pass


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db(app, client):
    client.get("/health")
    return app._db


def _register(client, email):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code in (200, 201), resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _make_admin(db, user_id):
    with db.get_conn() as conn:
        conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))


def _enable_campaign(client, headers):
    resp = client.put(
        "/v1/admin/poetry/theme-campaign",
        headers=headers,
        json={
            "enabled": True,
            "title": "为诗词补上主题",
            "subtitle": "选一个主题，帮它归位",
            "ends_at": "",
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def _seed_poems(db):
    return [
        db.insert_poem(title="静夜思", author="李白", dynasty="唐", content="床前明月光，疑是地上霜。"),
        db.insert_poem(title="春晓", author="孟浩然", dynasty="唐", content="春眠不觉晓，处处闻啼鸟。"),
        db.insert_poem(title="江雪", author="柳宗元", dynasty="唐", content="千山鸟飞绝，万径人踪灭。"),
    ]


def test_themes_endpoint_lists_controlled_vocabulary(client, db):
    resp = client.get("/v1/poetry/themes")
    assert resp.status_code == 200
    names = [item["name"] for item in resp.get_json()["themes"]]
    assert names == list(POETRY_THEMES)
    assert "山水田园" in names and "其他" in names


def test_campaign_defaults_disabled_and_admin_can_toggle(client, db):
    resp = client.get("/v1/poetry/theme-campaign")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["enabled"] is False
    assert body["configured"] is False

    user_id, user_headers = _register(client, "poetry-user@test.com")
    denied = client.put(
        "/v1/admin/poetry/theme-campaign",
        headers=user_headers,
        json={"enabled": True},
    )
    assert denied.status_code == 403

    admin_id, admin_headers = _register(client, "poetry-admin@test.com")
    _make_admin(db, admin_id)
    saved = _enable_campaign(client, admin_headers)
    assert saved["enabled"] is True and saved["active"] is True
    assert saved["title"] == "为诗词补上主题"

    public = client.get("/v1/poetry/theme-campaign").get_json()
    assert public["enabled"] is True
    assert public["title"] == "为诗词补上主题"

    bad = client.put(
        "/v1/admin/poetry/theme-campaign",
        headers=admin_headers,
        json={"enabled": True, "ends_at": "not-a-date"},
    )
    assert bad.status_code == 400


def test_admin_summary_list_and_patch(client, db):
    admin_id, admin_headers = _register(client, "poetry-admin2@test.com")
    _make_admin(db, admin_id)
    ids = _seed_poems(db)
    with db.get_conn() as conn:
        conn.execute("UPDATE poems SET theme = '思乡怀人' WHERE id = ?", (ids[0],))

    summary = client.get("/v1/admin/poetry/theme-summary", headers=admin_headers)
    assert summary.status_code == 200, summary.get_json()
    data = summary.get_json()
    assert data["total"] == 3
    assert data["themed"] == 1
    assert data["missing"] == 2
    assert data["distribution"] == [{"name": "思乡怀人", "count": 1}]

    listing = client.get(
        "/v1/admin/poetry/poems?missing_theme=1&page=1&page_size=10",
        headers=admin_headers,
    )
    assert listing.status_code == 200
    items = listing.get_json()["items"]
    assert listing.get_json()["total"] == 2
    assert {item["id"] for item in items} == {ids[1], ids[2]}

    invalid = client.patch(
        f"/v1/admin/poetry/poems/{ids[1]}",
        headers=admin_headers,
        json={"theme": "不存在的主题"},
    )
    assert invalid.status_code == 400

    patched = client.patch(
        f"/v1/admin/poetry/poems/{ids[1]}",
        headers=admin_headers,
        json={"theme": "山水田园"},
    )
    assert patched.status_code == 200, patched.get_json()
    assert patched.get_json()["poem"]["theme"] == "山水田园"

    after = client.get("/v1/admin/poetry/theme-summary", headers=admin_headers).get_json()
    assert after["themed"] == 2 and after["missing"] == 1


def test_user_submit_and_admin_approve(client, db):
    admin_id, admin_headers = _register(client, "poetry-admin3@test.com")
    _make_admin(db, admin_id)
    _enable_campaign(client, admin_headers)
    ids = _seed_poems(db)

    user_id, user_headers = _register(client, "poetry-contrib@test.com")

    bad = client.post(
        f"/v1/poetry/poems/{ids[0]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "无效主题"},
    )
    assert bad.status_code == 400

    created = client.post(
        f"/v1/poetry/poems/{ids[0]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "思乡怀人", "note": "举头望明月"},
    )
    assert created.status_code == 201, created.get_json()
    suggestion_id = created.get_json()["suggestion"]["id"]

    updated = client.post(
        f"/v1/poetry/poems/{ids[0]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "山水田园"},
    )
    assert updated.status_code == 200
    assert updated.get_json()["suggestion"]["id"] == suggestion_id

    mine = client.get("/v1/poetry/theme-suggestions/mine", headers=user_headers)
    assert mine.status_code == 200
    assert mine.get_json()["items"][0]["status"] == "pending"

    pending = client.get(
        "/v1/admin/poetry/theme-suggestions?status=pending", headers=admin_headers
    )
    assert pending.status_code == 200
    rows = pending.get_json()["items"]
    assert len(rows) == 1
    assert rows[0]["theme"] == "山水田园"
    assert rows[0]["poem_title"] == "静夜思"

    approved = client.post(
        f"/v1/admin/poetry/theme-suggestions/{suggestion_id}/approve",
        headers=admin_headers,
    )
    assert approved.status_code == 200, approved.get_json()
    assert client.get(f"/v1/poetry/{ids[0]}").get_json()["theme"] == "山水田园"

    again = client.post(
        f"/v1/poetry/poems/{ids[0]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "咏物言志"},
    )
    assert again.status_code == 409


def test_user_reject_then_resubmit(client, db):
    admin_id, admin_headers = _register(client, "poetry-admin4@test.com")
    _make_admin(db, admin_id)
    _enable_campaign(client, admin_headers)
    ids = _seed_poems(db)
    _, user_headers = _register(client, "poetry-contrib2@test.com")

    created = client.post(
        f"/v1/poetry/poems/{ids[1]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "节日时令"},
    )
    suggestion_id = created.get_json()["suggestion"]["id"]

    rejected = client.post(
        f"/v1/admin/poetry/theme-suggestions/{suggestion_id}/reject",
        headers=admin_headers,
    )
    assert rejected.status_code == 200
    summary = client.get("/v1/admin/poetry/theme-summary", headers=admin_headers).get_json()
    assert summary["rejected_suggestions"] == 1
    assert summary["missing"] == 3

    resubmit = client.post(
        f"/v1/poetry/poems/{ids[1]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "咏春惜春"},
    )
    assert resubmit.status_code == 200
    assert resubmit.get_json()["suggestion"]["status"] == "pending"


def test_campaign_closed_blocks_user_flow(client, db):
    ids = _seed_poems(db)
    _, user_headers = _register(client, "poetry-closed@test.com")

    nxt = client.get("/v1/poetry/theme-campaign/next")
    assert nxt.status_code == 403
    assert nxt.get_json()["error"] == "campaign_closed"

    submit = client.post(
        f"/v1/poetry/poems/{ids[0]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "思乡怀人"},
    )
    assert submit.status_code == 403


def test_campaign_next_returns_untagged_poem_and_admin_patch_resolves(client, db):
    admin_id, admin_headers = _register(client, "poetry-admin5@test.com")
    _make_admin(db, admin_id)
    _enable_campaign(client, admin_headers)
    ids = _seed_poems(db)
    with db.get_conn() as conn:
        conn.execute("UPDATE poems SET theme = '思乡怀人' WHERE id = ?", (ids[0],))

    _, user_headers = _register(client, "poetry-contrib3@test.com")
    nxt = client.get("/v1/poetry/theme-campaign/next?exclude=999999", headers=user_headers)
    assert nxt.status_code == 200
    body = nxt.get_json()
    assert body["completed"] is False
    assert body["poem"]["id"] in {ids[1], ids[2]}
    assert body["poem"]["theme"] == ""

    created = client.post(
        f"/v1/poetry/poems/{ids[2]}/theme-suggestions",
        headers=user_headers,
        json={"theme": "咏物言志"},
    )
    assert created.status_code == 201

    # Admin manually finalizes a different theme → pending suggestion auto-rejected.
    patched = client.patch(
        f"/v1/admin/poetry/poems/{ids[2]}",
        headers=admin_headers,
        json={"theme": "隐逸闲适"},
    )
    assert patched.status_code == 200
    rows = client.get(
        "/v1/admin/poetry/theme-suggestions?status=rejected", headers=admin_headers
    ).get_json()["items"]
    assert any(row["poem_id"] == ids[2] and row["status"] == "rejected" for row in rows)
