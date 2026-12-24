"""Paid invite redemption must go through the ledger, not a bare tier UPDATE.

Issue #33 residual: referral_routes.py used to裸写 UPDATE users SET tier,
bypassing subscription rows and cross-track arbitration.
"""
from __future__ import annotations


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_paid_invite_writes_subscription_and_recomputes(client, app):
    inviter_id, inviter_headers = _register(client, "ledger-ref-inviter@test.com")
    redeemer_id, redeemer_headers = _register(client, "ledger-ref-redeemer@test.com")

    created = client.post(
        "/v1/referral/create",
        headers=inviter_headers,
        json={"purpose": "referral", "tier_grant": "pro"},
    )
    assert created.status_code == 201, created.get_json()
    code = created.get_json()["code"]

    used = client.post(
        "/v1/referral/use",
        headers=redeemer_headers,
        json={"code": code},
    )
    assert used.status_code == 200, used.get_json()
    assert used.get_json()["tier_granted"] == "pro"

    db = app._db
    with app.app_context():
        subscription = db.get_subscription(redeemer_id)
        user = db.get_user_by_id(redeemer_id)

    # A subscription row must exist, sourced from the invite, still active.
    assert subscription is not None
    assert subscription["tier"] == "pro"
    assert subscription["plan_id"].startswith("invite:")
    assert subscription["status"] == "active"

    # Tier itself is derived from that row by the ledger.
    assert user["tier"] == "pro"


def test_paid_invite_recomputes_tier_from_subscription_row(client, app):
    """Tier must come from the ledger, not a bare UPDATE.

    NOTE: local SQLite subscriptions.user_id is UNIQUE — one row per user — so a
    second grant overwrites the first. True multi-track arbitration (A 轨 pro
    surviving a B 轨 expiry) is a PG concern and is covered in
    test_ledger_recompute.py against a rebuilt multi-row table. Here we assert
    the referral path always writes a row and derives tier from it.
    """
    inviter_id, inviter_headers = _register(client, "ledger-ref-i2@test.com")
    redeemer_id, redeemer_headers = _register(client, "ledger-ref-r2@test.com")

    created = client.post(
        "/v1/referral/create",
        headers=inviter_headers,
        json={"purpose": "referral", "tier_grant": "supporter"},
    )
    assert created.status_code == 201, created.get_json()
    code = created.get_json()["code"]

    used = client.post(
        "/v1/referral/use",
        headers=redeemer_headers,
        json={"code": code},
    )
    assert used.status_code == 200, used.get_json()

    db = app._db
    with app.app_context():
        subscription = db.get_subscription(redeemer_id)
        user = db.get_user_by_id(redeemer_id)
    # Both the row and the derived tier agree — no bare-tier drift.
    assert subscription["tier"] == "supporter"
    assert user["tier"] == "supporter"
