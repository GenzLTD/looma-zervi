#!/usr/bin/env python3
"""为 PostgreSQL 生产库补/升级 jobfair_checkins 表（幂等）。

本地 SQLite schema 使用 datetime('now')；PG 真源必须使用 timestamptz / now()。
本脚本只处理这一张表，避免把整份 SQLite product_schema 直接送进 PG。

身份扩展：jobseeker（登录用户，user_id 非空）与 visitor（访客，user_id 为 NULL，
以 NTAG 短 ID 标识）。因此对已有表做 ADD COLUMN IF NOT EXISTS + DROP NOT NULL，
保留 user_id 外键（NULL 不触发 FK），幂等且兼容已有签到数据。

授权桥第一层（passport 绑定会话）：追加 bind_session_id / bind_status / bound_at /
revoked_at 四列 + "同一 (short_id,event_id) 只允许一个 active" 的部分唯一索引。
新列全部可空，历史签到行 bind_status 为 NULL（既非 active 也非撤销），不触发唯一约束。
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


MIGRATION_SQL = """
CREATE TABLE IF NOT EXISTS jobfair_checkins (
    id               text PRIMARY KEY,
    user_id          text REFERENCES users(id),   -- 可空：visitor 为 NULL
    identity_type    text NOT NULL DEFAULT 'jobseeker',
    short_id         text,
    visitor_relation text,
    event_id         text NOT NULL,
    intent           text NOT NULL DEFAULT '',
    checked_in_at    timestamptz NOT NULL DEFAULT now(),
    -- 授权桥第一层：短 ID 是关联句柄，绑定会话是服务端锚点
    bind_session_id  text,                              -- 绑定会话 UUID；NULL=未绑定
    bind_status      text,                              -- active / superseded / revoked / NULL
    bound_at         timestamptz,
    revoked_at       timestamptz
);

CREATE INDEX IF NOT EXISTS idx_jobfair_checkins_user
    ON jobfair_checkins(user_id, checked_in_at DESC);

-- 兼容已有 PG 表（含真实签到数据）：幂等加列 + 放宽 user_id 约束。
-- ADD COLUMN IF NOT EXISTS 对已存在的表/列都安全；DROP NOT NULL 保留外键（NULL 不触发 FK）。
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS identity_type text NOT NULL DEFAULT 'jobseeker';
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS short_id text;
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS visitor_relation text;
ALTER TABLE jobfair_checkins
    ALTER COLUMN user_id DROP NOT NULL;

-- short_id 索引必须在 ADD COLUMN 之后创建：已有表上 CREATE TABLE IF NOT EXISTS
-- 会跳过，若索引先于加列执行会报 column "short_id" does not exist。
CREATE INDEX IF NOT EXISTS idx_jobfair_checkins_short_id
    ON jobfair_checkins(short_id, event_id);

-- 兼容旧数据：identity_type 为空则填 jobseeker，再收紧非空约束。
UPDATE jobfair_checkins
   SET identity_type = 'jobseeker'
 WHERE identity_type IS NULL;

-- event_id 不自动补值；若已有空值，下面的 SET NOT NULL 会在事务内失败。
ALTER TABLE jobfair_checkins
    ALTER COLUMN event_id SET NOT NULL;

UPDATE jobfair_checkins
   SET intent = ''
 WHERE intent IS NULL;
ALTER TABLE jobfair_checkins
    ALTER COLUMN intent SET DEFAULT '',
    ALTER COLUMN intent SET NOT NULL;

UPDATE jobfair_checkins
   SET checked_in_at = now()
 WHERE checked_in_at IS NULL;
ALTER TABLE jobfair_checkins
    ALTER COLUMN checked_in_at SET DEFAULT now(),
    ALTER COLUMN checked_in_at SET NOT NULL;

-- 授权桥第一层：绑定会话四列（幂等加列；新列可空，历史行保持 NULL 不受约束）。
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS bind_session_id text;
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS bind_status text;
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS bound_at timestamptz;
ALTER TABLE jobfair_checkins
    ADD COLUMN IF NOT EXISTS revoked_at timestamptz;

-- 唯一 active 同样必须在加列之后创建；历史行 bind_status IS NULL 不进索引。
CREATE UNIQUE INDEX IF NOT EXISTS uq_jobfair_checkins_active_bind
    ON jobfair_checkins(short_id, event_id)
    WHERE bind_status = 'active';
"""


def build_script(dry_run: bool) -> str:
    return "\n".join(
        [
            "BEGIN;",
            MIGRATION_SQL,
            "ROLLBACK;" if dry_run else "COMMIT;",
        ]
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="补 PostgreSQL jobfair_checkins 表")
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
        print(f"[FATAL] 找不到 psql：{psql_bin}", file=sys.stderr)
        return 2

    try:
        existed = scalar(
            psql_bin,
            conn,
            password,
            "SELECT to_regclass('public.jobfair_checkins') IS NOT NULL",
        )
    except RuntimeError as exc:
        print(f"[FATAL] 连接 / 探测失败：{exc}", file=sys.stderr)
        return 2

    proc = run_sql(psql_bin, conn, password, build_script(args.dry_run))
    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        print(f"[FATAL] psql 退出码 {proc.returncode}", file=sys.stderr)
        if proc.stderr.strip():
            print(proc.stderr.rstrip(), file=sys.stderr)
        return 1

    mode = "DRY-RUN（已回滚）" if args.dry_run else "APPLY（已提交）"
    state = "已存在，已对齐" if existed == "t" else "已新建"
    print(f"[OK] {mode}: jobfair_checkins {state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
