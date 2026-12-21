#!/usr/bin/env python3
"""把 genzltd 对齐到 main 代码真源（core_schema + product_schema）。

背景：追平 main 后代码真源为 80 表 / 3 view，genzltd 仍缺 18 张表与 3 个 view。
本脚本只做「补齐」——用 CREATE TABLE IF NOT EXISTS / CREATE OR REPLACE VIEW，
绝不删除 genzltd 已存在的表（其中 jobfair_checkins 有真实签到数据、seeking_sessions
被代码读写，删除会破坏功能）。

方言：SQLite 的 datetime('now') 一律转 PG 原生 timestamptz DEFAULT now()，
与 genzltd 现有 67 张表的时间戳列方言保持一致。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from migrate_tenants_pg import resolve_conn, run_sql, scalar

# 18 张缺失表。顺序遵循 FK 依赖：invitations 先于 invitation_redemptions，
# columns 先于 articles；其余仅引用已存在的 users。
MIGRATION_SQL = """
CREATE TABLE IF NOT EXISTS invitations (
    id                text PRIMARY KEY,
    tenant            text NOT NULL,
    audience          text NOT NULL,
    purpose           text NOT NULL,
    issuer_sub        text NOT NULL,
    recipient_sub     text,
    status            text NOT NULL DEFAULT 'active',
    max_redemptions   integer NOT NULL DEFAULT 1,
    redemption_count  integer NOT NULL DEFAULT 0,
    device_policy     text NOT NULL DEFAULT 'not_required',
    extensions_json   text NOT NULL DEFAULT '{}',
    idempotency_key   text NOT NULL UNIQUE,
    issued_at         timestamptz NOT NULL,
    expires_at        timestamptz NOT NULL,
    created_at        timestamptz DEFAULT now(),
    updated_at        timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS invitation_redemptions (
    id                       text PRIMARY KEY,
    invitation_id            text NOT NULL REFERENCES invitations(id),
    audience                 text NOT NULL,
    purpose                  text NOT NULL,
    redeemer_sub             text NOT NULL,
    device_verification_json text NOT NULL DEFAULT '{}',
    idempotency_key          text NOT NULL UNIQUE,
    redeemed_at              timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS invite_redemptions (
    id          text PRIMARY KEY,
    code        text NOT NULL,
    used_by     text NOT NULL,
    used_at     timestamptz DEFAULT now(),
    UNIQUE(code, used_by)
);

CREATE TABLE IF NOT EXISTS tenant_audience_policies (
    tenant        text NOT NULL,
    audience      text NOT NULL,
    purpose       text NOT NULL,
    issue_allowed integer NOT NULL DEFAULT 0,
    device_policy text NOT NULL DEFAULT 'not_required',
    PRIMARY KEY (tenant, audience, purpose)
);

CREATE TABLE IF NOT EXISTS device_credentials (
    credential_id  text PRIMARY KEY,
    principal_sub  text NOT NULL,
    audience       text NOT NULL,
    verifier_ref   text NOT NULL,
    status         text NOT NULL DEFAULT 'active',
    enrolled_at    timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS device_counter (
    credential_id text PRIMARY KEY,
    last_cnt      integer NOT NULL DEFAULT 0,
    updated_at    timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS device_challenges (
    challenge_id      text PRIMARY KEY,
    nonce             text NOT NULL,
    audience          text NOT NULL,
    principal_binding text NOT NULL,
    purpose           text NOT NULL,
    invitation_id     text NOT NULL,
    expires_at        timestamptz NOT NULL,
    consumed          integer NOT NULL DEFAULT 0,
    created_at        timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pop_replay (
    jti           text PRIMARY KEY,
    credential_id text NOT NULL,
    expire_at     timestamptz NOT NULL,
    seen_at       timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS signal_dlq (
    id              text PRIMARY KEY,
    nonce           text NOT NULL UNIQUE,
    signal_type     text NOT NULL,
    body            text NOT NULL,
    reason          text NOT NULL,
    attempts        integer NOT NULL DEFAULT 0,
    last_error      text,
    moved_at        timestamptz DEFAULT now(),
    replayed_at     timestamptz
);

CREATE TABLE IF NOT EXISTS signal_outbox (
    id              text PRIMARY KEY,
    nonce           text NOT NULL UNIQUE,
    signal_type     text NOT NULL,
    body            text NOT NULL,
    status          text NOT NULL DEFAULT 'pending',
    attempts        integer NOT NULL DEFAULT 0,
    last_error      text,
    created_at      timestamptz DEFAULT now(),
    delivered_at    timestamptz
);

CREATE TABLE IF NOT EXISTS sms_code_sessions (
    id          text PRIMARY KEY,
    phone       text NOT NULL,
    region      text DEFAULT 'cn',
    code_hash   text NOT NULL,
    expires_at  timestamptz NOT NULL,
    sent_at     timestamptz NOT NULL,
    used        integer DEFAULT 0
);

CREATE TABLE IF NOT EXISTS account_deletions (
    id           text PRIMARY KEY,
    user_id      text NOT NULL REFERENCES users(id),
    email_before text,
    requested_at timestamptz,
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS app_config (
    key        text PRIMARY KEY,
    value      text,
    updated_at timestamptz
);

CREATE TABLE IF NOT EXISTS columns (
    id            text PRIMARY KEY,
    driver_id     text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    slug          text NOT NULL,
    name          text NOT NULL,
    description   text,
    content_type  text NOT NULL DEFAULT 'article',
    icon          text,
    sort_order    integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (driver_id, slug)
);

CREATE TABLE IF NOT EXISTS articles (
    id                text PRIMARY KEY,
    driver_id         text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    column_id         text REFERENCES columns(id),
    title             text NOT NULL,
    slug              text NOT NULL,
    excerpt           text,
    content           text NOT NULL,
    tags              text DEFAULT '',
    status            text NOT NULL DEFAULT 'published',
    view_count        integer NOT NULL DEFAULT 0,
    comment_count     integer NOT NULL DEFAULT 0,
    content_embedding text DEFAULT NULL,
    published_at      timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (driver_id, slug)
);

CREATE TABLE IF NOT EXISTS derived_profiles (
    user_id                  text PRIMARY KEY REFERENCES users(id),
    skill_vector_json        text NOT NULL DEFAULT '{}',
    growth_curve_json        text NOT NULL DEFAULT '[]',
    motivation_pattern_json  text NOT NULL DEFAULT '{}',
    data_density             real NOT NULL DEFAULT 0,
    confidence_overall       text NOT NULL DEFAULT 'low',
    hypothesis_weight        real NOT NULL DEFAULT 1.0,
    computed_at              timestamptz NOT NULL,
    version                  text NOT NULL DEFAULT 'derived_profile_v1'
);

CREATE TABLE IF NOT EXISTS driver_profiles (
    id            text PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    display_name  text,
    tagline       text,
    avatar_url    text,
    bio           text,
    show_resume   integer NOT NULL DEFAULT 1,
    show_mbti     integer NOT NULL DEFAULT 1,
    show_social   integer NOT NULL DEFAULT 1,
    show_columns  integer NOT NULL DEFAULT 1,
    theme         text NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS spread_bonus_grants (
    id          text PRIMARY KEY,
    inviter_id  text NOT NULL,
    invitee_id  text NOT NULL,
    xp          integer NOT NULL,
    created_at  timestamptz DEFAULT now(),
    UNIQUE(inviter_id, invitee_id)
);

-- 3 个 core view（signal_ingest 已存在，signal_dlq/outbox 见上）
CREATE OR REPLACE VIEW v_core_signal_dlq AS SELECT * FROM signal_dlq;
CREATE OR REPLACE VIEW v_core_signal_ingest AS SELECT * FROM signal_ingest;
CREATE OR REPLACE VIEW v_core_signal_outbox AS SELECT * FROM signal_outbox;
"""

EXPECTED_TABLES = [
    "invitations", "invitation_redemptions", "invite_redemptions",
    "tenant_audience_policies", "device_credentials", "device_counter",
    "device_challenges", "pop_replay", "signal_dlq", "signal_outbox",
    "sms_code_sessions", "account_deletions", "app_config", "columns",
    "articles", "derived_profiles", "driver_profiles", "spread_bonus_grants",
]
EXPECTED_VIEWS = ["v_core_signal_dlq", "v_core_signal_ingest", "v_core_signal_outbox"]


def build_script(dry_run: bool) -> str:
    return "\n".join(
        ["BEGIN;", MIGRATION_SQL, "ROLLBACK;" if dry_run else "COMMIT;"]
    )


def existing_count(psql_bin, conn, password, names, kind) -> int:
    n = 0
    for name in names:
        reg = "to_regclass('public.%s')" % name if kind == "table" else "to_regclass('public.%s')" % name
        try:
            if scalar(psql_bin, conn, password, "SELECT %s IS NOT NULL" % reg) == "t":
                n += 1
        except RuntimeError:
            pass
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="补齐 genzltd 到 main 代码真源（18 表 + 3 view）")
    ap.add_argument("--db", help="目标库（默认 genzltd）")
    ap.add_argument("--host", help="PG 主机")
    ap.add_argument("--port", type=int, help="PG 端口")
    ap.add_argument("--user", help="PG 用户")
    ap.add_argument("--password", help="PG 密码")
    ap.add_argument("--psql", help="psql 可执行文件路径")
    ap.add_argument(
        "--env",
        default=str(Path(__file__).resolve().parents[1] / ".env"),
        help="PG_* 来源 .env（默认 backend/.env）",
    )
    ap.add_argument("--dry-run", action="store_true", help="末尾 ROLLBACK，不改动数据库")
    args = ap.parse_args()

    conn, password, psql_bin = resolve_conn(args)
    if not Path(psql_bin).exists() and not shutil.which(psql_bin):
        print("[FATAL] 找不到 psql：%s" % psql_bin, file=sys.stderr)
        return 2

    try:
        t_before = existing_count(psql_bin, conn, password, EXPECTED_TABLES, "table")
        v_before = existing_count(psql_bin, conn, password, EXPECTED_VIEWS, "view")
    except RuntimeError as exc:
        print("[FATAL] 连接 / 探测失败：%s" % exc, file=sys.stderr)
        return 2

    proc = run_sql(psql_bin, conn, password, build_script(args.dry_run))
    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        print("[FATAL] psql 退出码 %d" % proc.returncode, file=sys.stderr)
        if proc.stderr.strip():
            print(proc.stderr.rstrip(), file=sys.stderr)
        return 1

    t_after = existing_count(psql_bin, conn, password, EXPECTED_TABLES, "table")
    v_after = existing_count(psql_bin, conn, password, EXPECTED_VIEWS, "view")
    mode = "DRY-RUN（已回滚）" if args.dry_run else "APPLY（已提交）"
    print("[OK] %s: 目标表 %d 张（前 %d / 后 %d），view %d 个（前 %d / 后 %d）"
          % (mode, len(EXPECTED_TABLES), t_before, t_after,
             len(EXPECTED_VIEWS), v_before, v_after))
    return 0


if __name__ == "__main__":
    sys.exit(main())
