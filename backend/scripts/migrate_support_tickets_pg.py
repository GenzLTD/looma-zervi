#!/usr/bin/env python3
"""为 PostgreSQL genzltd 补 P1 admin 客服工单两张表（幂等）。

来源：origin/main 3 个 admin 提交（be8a1f8 / f13d731 / ea46a81）在
backend/src/db/product_schema.sql 新增 support_tickets / support_ticket_messages。
SQLite 侧用 datetime('now')；PG 真源按 genzltd 现有惯例用 timestamptz / now()。
本脚本只处理这两张表，不碰其它对象。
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
CREATE TABLE IF NOT EXISTS support_tickets (
    id                text PRIMARY KEY,
    ticket_no         text UNIQUE NOT NULL,
    user_id           text REFERENCES users(id),
    subject           text NOT NULL,
    category          text NOT NULL DEFAULT 'general',
    priority          text NOT NULL DEFAULT 'normal',
    status            text NOT NULL DEFAULT 'open',
    assignee_id       text,
    created_by        text NOT NULL,
    source            text NOT NULL DEFAULT 'admin',
    sla_due_at        timestamptz,
    first_response_at timestamptz,
    resolved_at       timestamptz,
    closed_at         timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_status
    ON support_tickets(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_user
    ON support_tickets(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_tickets_assignee
    ON support_tickets(assignee_id, status);

CREATE TABLE IF NOT EXISTS support_ticket_messages (
    id          text PRIMARY KEY,
    ticket_id   text NOT NULL REFERENCES support_tickets(id),
    author_id   text NOT NULL,
    author_role text NOT NULL DEFAULT 'user',
    body        text NOT NULL,
    is_internal integer DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_support_ticket_messages_ticket
    ON support_ticket_messages(ticket_id, created_at);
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
    ap = argparse.ArgumentParser(description="补 PostgreSQL genzltd 的 admin 工单两张表")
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
        before = scalar(
            psql_bin,
            conn,
            password,
            "SELECT to_regclass('public.support_tickets') IS NOT NULL || ',' || "
            "to_regclass('public.support_ticket_messages') IS NOT NULL",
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
    print(f"[OK] {mode}: support_tickets / support_ticket_messages（事前存在={before}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
