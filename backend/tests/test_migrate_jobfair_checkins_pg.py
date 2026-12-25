"""PostgreSQL 签到表迁移的方言门禁。"""
from __future__ import annotations

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "migrate_jobfair_checkins_pg.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("migrate_jobfair_checkins_pg", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pg_migration_uses_native_timestamp():
    module = _load_script()
    assert "timestamptz" in module.MIGRATION_SQL
    assert "DEFAULT now()" in module.MIGRATION_SQL
    assert "datetime('now')" not in module.MIGRATION_SQL


def test_pg_migration_aligns_existing_columns():
    module = _load_script()
    assert "ALTER COLUMN event_id SET NOT NULL" in module.MIGRATION_SQL
    assert "UPDATE jobfair_checkins\n   SET intent = ''" in module.MIGRATION_SQL
    assert "ALTER COLUMN intent SET DEFAULT ''" in module.MIGRATION_SQL
    assert "ALTER COLUMN intent SET NOT NULL" in module.MIGRATION_SQL
    assert "UPDATE jobfair_checkins\n   SET checked_in_at = now()" in module.MIGRATION_SQL
    assert "ALTER COLUMN checked_in_at SET DEFAULT now()" in module.MIGRATION_SQL
    assert "ALTER COLUMN checked_in_at SET NOT NULL" in module.MIGRATION_SQL


def test_pg_migration_adds_identity_columns():
    module = _load_script()
    sql = module.MIGRATION_SQL
    assert "ADD COLUMN IF NOT EXISTS identity_type text NOT NULL DEFAULT 'jobseeker'" in sql
    assert "ADD COLUMN IF NOT EXISTS short_id text" in sql
    assert "ADD COLUMN IF NOT EXISTS visitor_relation text" in sql
    assert "ALTER COLUMN user_id DROP NOT NULL" in sql


def test_pg_migration_creates_short_id_index_after_add_column():
    """已有旧表会跳过 CREATE TABLE，故 short_id 索引必须在 ADD COLUMN 之后。"""
    module = _load_script()
    sql = module.MIGRATION_SQL
    add_col = sql.index("ADD COLUMN IF NOT EXISTS short_id text")
    create_idx = sql.index("idx_jobfair_checkins_short_id\n    ON jobfair_checkins(short_id")
    assert create_idx > add_col, "short_id 索引必须先 ADD COLUMN 再建，否则旧表升级报列不存在"


def test_pg_migration_adds_bind_session_columns():
    module = _load_script()
    sql = module.MIGRATION_SQL
    for col in ("bind_session_id text", "bind_status text", "bound_at timestamptz",
                "revoked_at timestamptz"):
        assert f"ADD COLUMN IF NOT EXISTS {col}" in sql


def test_pg_migration_creates_active_bind_index_after_add_column():
    """旧表升级会跳过 CREATE TABLE，唯一 active 索引必须在 bind_status 加列之后。"""
    module = _load_script()
    sql = module.MIGRATION_SQL
    add_col = sql.index("ADD COLUMN IF NOT EXISTS bind_status text")
    create_idx = sql.index("uq_jobfair_checkins_active_bind\n    ON jobfair_checkins")
    assert create_idx > add_col, "active 唯一索引必须先加 bind_status 列，否则旧表升级报列不存在"
    assert "WHERE bind_status = 'active'" in sql


def test_pg_migration_transaction_is_rollback_or_commit():
    module = _load_script()
    assert "ROLLBACK;" in module.build_script(dry_run=True)
    assert "COMMIT;" not in module.build_script(dry_run=True)
    assert "COMMIT;" in module.build_script(dry_run=False)
    assert "ROLLBACK;" not in module.build_script(dry_run=False)
