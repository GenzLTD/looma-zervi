"""Tests for GET /v1/referral/graph (PR #65 owner review requirements).

Covers: no-auth 401, empty network measured=true, 1/2/3-degree BFS, funnel
scope, privacy-safe display names, hub excludes root, meta scope annotation,
and that raw exceptions are never leaked to the client.
"""
import os
import tempfile
import uuid

import jwt
import pytest

from src.app import create_app


@pytest.fixture
def app():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.environ["DATABASE_PATH"] = path
    os.environ["JWT_SECRET"] = "test-secret"
    os.environ["WECHAT_DEV_MODE"] = "true"
    os.environ["DEEPSEEK_API_KEY"] = "skip"
    os.environ["PAYMENT_STUB_MODE"] = "true"
    os.environ["THOMAS_CORE_MODE"] = "inprocess"
    application = create_app("testing")
    yield application
    os.unlink(path)


@pytest.fixture
def client(app):
    return app.test_client()


def _register(client, email, name=""):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "secret123", "name": name},
    )
    assert resp.status_code == 201, resp.get_json()
    token = resp.get_json()["access_token"]
    claims = jwt.decode(token, "test-secret", algorithms=["HS256"], issuer="looma")
    uid = claims.get("sub") or claims.get("user_id") or claims.get("uid")
    assert uid, f"no user id in claims: {claims.keys()}"
    return token, uid


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _add_edge(app, code, inviter_id, used_by_id, tier_grant="free"):
    """Insert a fission edge: inviter created `code`, used_by redeemed it."""
    with app._db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO invite_codes (id, code, created_by, tier_grant) "
            "VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), code, inviter_id, tier_grant),
        )
        conn.execute(
            "INSERT OR IGNORE INTO invite_redemptions (id, code, used_by) "
            "VALUES (?, ?, ?)",
            (str(uuid.uuid4()), code, used_by_id),
        )


def test_graph_requires_auth(client):
    """No auth → 401 (route exists and is protected, not 404)."""
    resp = client.get("/v1/referral/graph")
    assert resp.status_code == 401


def test_graph_empty_network_is_measured(client):
    token, _ = _register(client, "root@test.com")
    resp = client.get("/v1/referral/graph", headers=_auth(token))
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["degrees"] == {"one": [], "two": [], "three": []}
    assert body["upstream"] == []
    assert body["hub"] is None
    assert body["meta"]["measured"] is True
    assert body["meta"]["max_depth"] == 3
    assert body["funnel"]["codes_created"] == 0
    assert body["funnel"]["redeem_rate"] == 0.0


def test_graph_bfs_three_degrees(app, client):
    """root → a1 → a2 → a3 mapped to degrees one/two/three."""
    tok_root, root = _register(client, "root@test.com")
    _, a1 = _register(client, "a1@test.com")
    _, a2 = _register(client, "a2@test.com")
    _, a3 = _register(client, "a3@test.com")
    _add_edge(app, "C1", root, a1)
    _add_edge(app, "C2", a1, a2)
    _add_edge(app, "C3", a2, a3)

    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["root_user_id"] == root
    assert [n["user_id"] for n in body["degrees"]["one"]] == [a1]
    assert [n["user_id"] for n in body["degrees"]["two"]] == [a2]
    assert [n["user_id"] for n in body["degrees"]["three"]] == [a3]
    assert body["degrees"]["one"][0]["via_code"] == "C1"
    # depth>0 nodes carry the privacy-safe name of the inviting intermediary
    assert body["degrees"]["two"][0]["via_inviter"]
    assert body["degrees"]["three"][0]["via_inviter"]
    # no internal placeholder fields leaked
    for level in body["degrees"].values():
        for node in level:
            assert "_via_inviter_id" not in node


def test_graph_upstream(app, client):
    """A user who redeemed someone's code sees that person as upstream."""
    _, inviter = _register(client, "inv@test.com")
    tok_root, root = _register(client, "root@test.com")
    _add_edge(app, "C1", inviter, root)

    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 200
    body = resp.get_json()
    assert len(body["upstream"]) == 1
    assert body["upstream"][0]["user_id"] == inviter
    assert body["upstream"][0]["via_code"] == "C1"


def test_graph_funnel_scope_is_root_own_codes(app, client):
    """funnel counts only root's own codes; redeem_rate reflects that scope."""
    tok_root, root = _register(client, "root@test.com")
    _, a1 = _register(client, "a1@test.com")
    _, a2 = _register(client, "a2@test.com")
    _, outsider = _register(client, "out@test.com")
    # root created two codes, one redeemed; a1 created one code redeemed by a2
    _add_edge(app, "C1", root, a1)
    _add_edge(app, "C2", root, outsider)
    _add_edge(app, "C3", a1, a2)

    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 200
    body = resp.get_json()
    funnel = body["funnel"]
    assert funnel["codes_created"] == 2
    assert funnel["codes_redeemed"] == 2
    assert funnel["codes_unredeemed"] == 0
    assert funnel["redemptions"] == 2
    assert funnel["redeem_rate"] == 1.0
    # meta must disclose the two denominators differ
    assert body["meta"]["funnel_scope"] == "root_own_codes"
    assert body["meta"]["degrees_scope"] == "downstream_edges_of_root"


def test_graph_privacy_no_email_prefix_and_anonymous_fallback(app, client):
    """Display names never expose email prefixes; unnamed users are anonymous."""
    tok_root, root = _register(client, "root@test.com", name="RootUser")
    _, a1 = _register(client, "sensitive@company.com", name="")  # no name
    _, a2 = _register(client, "a2@test.com", name="NamedFriend")
    _, outsider = _register(client, "outsider@secret.com", name="OutsiderRealName")
    _add_edge(app, "C1", root, a1)
    _add_edge(app, "C2", a1, a2)
    # outsider is NOT in root's network — must not appear anywhere
    with app._db.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO invite_codes (id, code, created_by, tier_grant) "
            "VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), "CX", outsider, "free"),
        )

    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 200
    body = resp.get_json()
    raw = resp.get_data(as_text=True)

    one = body["degrees"]["one"][0]
    two = body["degrees"]["two"][0]
    # named user keeps their chosen name
    assert two["name"] == "NamedFriend"
    # unnamed user gets anonymous fallback, never email local-part
    assert one["name"] == f"星旅人{a1[:4]}"
    assert "sensitive" not in raw
    # outside-network PII never leaks
    assert "OutsiderRealName" not in raw
    assert "outsider@secret.com" not in raw
    assert outsider not in raw


def test_graph_hub_excludes_root(app, client):
    """A first-degree member who invited root must not count root in `brought`."""
    tok_root, root = _register(client, "root@test.com")
    _, a1 = _register(client, "a1@test.com")
    _, a2 = _register(client, "a2@test.com")
    _, a3 = _register(client, "a3@test.com")
    # a1 → root (a1 invited root), and a1 → a2, a1 → a3
    _add_edge(app, "C0", a1, root)
    _add_edge(app, "C1", root, a1)
    _add_edge(app, "C2", a1, a2)
    _add_edge(app, "C3", a1, a3)

    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 200
    hub = resp.get_json()["hub"]
    assert hub is not None
    # brought = {a2, a3}; root excluded — without discard(root) this would be 3
    assert hub["user_id"] == a1
    assert hub["brought_count"] == 2


def test_graph_error_message_is_generic(app, client, monkeypatch):
    """A backend failure returns a fixed message, never raw exception text."""
    tok_root, _ = _register(client, "root@test.com")

    real_db = app._db

    class BrokenDB:
        def get_conn(self):
            raise RuntimeError("SECRET_SQL_SCHEMA_DETAIL_1a2b3c")

        def __getattr__(self, name):
            # auth decorator resolves the user before the endpoint runs;
            # keep the real db for everything except get_conn().
            return getattr(real_db, name)

    monkeypatch.setattr(app, "_db", BrokenDB())
    resp = client.get("/v1/referral/graph", headers=_auth(tok_root))
    assert resp.status_code == 500
    body = resp.get_json()
    assert body["message"] == "graph_unavailable"
    assert "SECRET_SQL_SCHEMA_DETAIL" not in resp.get_data(as_text=True)
