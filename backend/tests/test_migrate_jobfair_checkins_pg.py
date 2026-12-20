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


def test_pg_migration_transaction_is_rollback_or_commit():
    module = _load_script()
    assert "ROLLBACK;" in module.build_script(dry_run=True)
    assert "COMMIT;" not in module.build_script(dry_run=True)
    assert "COMMIT;" in module.build_script(dry_run=False)
    assert "ROLLBACK;" not in module.build_script(dry_run=False)
