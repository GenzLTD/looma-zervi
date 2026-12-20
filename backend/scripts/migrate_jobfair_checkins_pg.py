#!/usr/bin/env python3
"""为 PostgreSQL 生产库补 jobfair_checkins 表（幂等）。

本地 SQLite schema 使用 datetime('now')；PG 真源必须使用 timestamptz / now()。
本脚本只处理这一张表，避免把整份 SQLite product_schema 直接送进 PG。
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
    id            text PRIMARY KEY,
    user_id       text NOT NULL REFERENCES users(id),
    event_id      text NOT NULL,
    intent        text NOT NULL DEFAULT '',
    checked_in_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_jobfair_checkins_user
    ON jobfair_checkins(user_id, checked_in_at DESC);

-- 兼容已有 PG 表：对齐到本地 SQLite schema 的约束和 PG 原生默认值。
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
