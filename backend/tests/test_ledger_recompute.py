"""Ledger rule (payment.v1.json 1.3.0): tier = max(active entitlements).

Regression for issue #33 acceptance criterion ③:
  A 轨 pro 未过期时 B 轨到期/退款，tier 不得被降成 B 轨结果。

NOTE: the production SQLite ``subscriptions.user_id`` is UNIQUE (one row per
user), so two-track arbitration lives in PG. To test the recompute TERMS
locally, these tests rebuild a multi-row subscriptions table in the throwaway
test DB — the recompute_user_tier() code under test is the real one.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["user"]["id"]


def _rebuild_multi_track(app):
    """Rebuild subscriptions WITHOUT the UNIQUE constraint for dual-track tests.

    Must be called AFTER the first request (app._db is lazily initialized).
    """
    db = app._db
    with app.app_context():
        with db.get_conn() as conn:
            conn.execute("DROP TABLE IF EXISTS subscriptions")
            conn.execute(
                """CREATE TABLE subscriptions (
                     id              TEXT PRIMARY KEY,
                     user_id         TEXT NOT NULL,
                     tier            TEXT NOT NULL,
                     plan_id         TEXT NOT NULL,
                     status          TEXT DEFAULT 'active',
                     started_at      TEXT DEFAULT (datetime('now')),
                     expires_at      TEXT NOT NULL,
                     auto_renew      INTEGER DEFAULT 0,
                     cancel_at_period_end INTEGER DEFAULT 0,
                     created_at      TEXT DEFAULT (datetime('now')),
                     updated_at      TEXT DEFAULT (datetime('now'))
                   )"""
            )
    return db


def _put_sub(db, app, user_id, tier, *, days=30, plan_id="test"):
    exp = (datetime.now() + timedelta(days=days)).isoformat()
    with app.app_context():
        with db.get_conn() as conn:
            conn.execute(
                """INSERT INTO subscriptions
                   (id, user_id, tier, plan_id, status, started_at, expires_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?)""",
                (uuid.uuid4().hex, user_id, tier, plan_id,
                 datetime.now().isoformat(), exp),
            )


def _setup(client, app, email):
    uid = _register(client, email)
    return uid, _rebuild_multi_track(app)


def test_recompute_no_subscription_is_free(client, app):
    uid, db = _setup(client, app, "ledger-none@test.com")
    assert db.recompute_user_tier(uid) == "free"
    with app.app_context():
        assert db.get_user_by_id(uid)["tier"] == "free"


def test_recompute_single_active_subscription(client, app):
    uid, db = _setup(client, app, "ledger-single@test.com")
    _put_sub(db, app, uid, "pro")
    assert db.recompute_user_tier(uid) == "pro"
    with app.app_context():
        assert db.get_user_by_id(uid)["tier"] == "pro"


def test_recompute_expired_subscription_does_not_count(client, app):
    uid, db = _setup(client, app, "ledger-expired@test.com")
    _put_sub(db, app, uid, "pro", days=-1)
    assert db.recompute_user_tier(uid) == "free"


def test_recompute_unknown_tier_never_promotes(client, app):
    uid, db = _setup(client, app, "ledger-unknown@test.com")
    _put_sub(db, app, uid, "garbage-tier")
    assert db.recompute_user_tier(uid) == "free"


def test_cross_track_b_track_expiry_cannot_demote_pro(client, app):
    """Acceptance ③: A 轨 pro 有效，B 轨 supporter 到期 → tier 仍是 pro。"""
    uid, db = _setup(client, app, "ledger-cross@test.com")
    _put_sub(db, app, uid, "pro", days=30, plan_id="track-a")
    _put_sub(db, app, uid, "supporter", days=-1, plan_id="track-b")
    assert db.recompute_user_tier(uid) == "pro"


def test_cross_track_recompute_after_highest_expires(client, app):
    """A 轨 pro 到期后，降到仍有效的 B 轨 supporter，而不是直接 free。"""
    uid, db = _setup(client, app, "ledger-cross2@test.com")
    _put_sub(db, app, uid, "pro", days=-1, plan_id="track-a")
    _put_sub(db, app, uid, "supporter", days=30, plan_id="track-b")
    assert db.recompute_user_tier(uid) == "supporter"


def test_cross_track_max_wins_regardless_order(client, app):
    """两条都有效时取最高档，与插入顺序无关。"""
    uid, db = _setup(client, app, "ledger-max@test.com")
    _put_sub(db, app, uid, "supporter", days=10, plan_id="track-b")
    _put_sub(db, app, uid, "enterprise", days=20, plan_id="track-a")
    assert db.recompute_user_tier(uid) == "enterprise"
