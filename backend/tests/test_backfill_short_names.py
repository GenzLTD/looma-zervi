"""展位简称回填脚本的回归测试（2027-01-01 真机验收教训）。

- dry-run 是只读预览：缺列时不得执行 ALTER（不能给预览带来 schema 副作用）
- 规则清洗：「中山市?」不得误剥「中山大学」类主体名
"""
from __future__ import annotations

import importlib.util
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backfill_company_short_names.py"


@pytest.fixture()
def tmp_path_real():
    """沙箱下 pytest tmp_path 可能 FileExistsError，用 tempfile 兜底。"""
    d = Path(tempfile.mkdtemp(prefix="booth-test-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _load_script():
    spec = importlib.util.spec_from_file_location("backfill_company_short_names", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── 规则清洗 ──────────────────────────────────────────────────────────────────

def test_rule_clean_keeps_zhongshan_university_prefix():
    m = _load_script()
    # 中山大学是主体名，不应被当「中山市」剥掉：9 字超限 → None，交给 DeepSeek
    assert m.rule_clean("中山大学附属第七医院") is None
    r = m.rule_clean("中山大学附属第七医院(深圳)")
    assert r is None or not r.startswith("大学附属")


def test_rule_clean_still_strips_zhongshan_city():
    m = _load_script()
    # 真正的中山市企业照常剥前缀
    assert m.rule_clean("中山市某某科技有限公司") == "某某科技"


def test_rule_clean_basic_cases():
    m = _load_script()
    assert m.rule_clean("华为技术有限公司") == "华为技术"
    assert m.rule_clean("温氏食品集团股份有限公司") == "温氏食品集团"
    assert m.rule_clean("佛山市南海区人民医院(华南理工大学附属第六医院)") == "南海区人民医院"


# ── dry-run 无 schema 副作用 ─────────────────────────────────────────────────

def _make_db(tmpdir: Path, with_short_cols: bool) -> Path:
    db = tmpdir / "booth.db"
    conn = sqlite3.connect(db)
    conn.execute(
        """CREATE TABLE companies (
               id TEXT PRIMARY KEY, name TEXT NOT NULL,
               booth_no TEXT DEFAULT '' DEFAULT '',
               created_at TEXT DEFAULT (datetime('now')))"""
    )
    if with_short_cols:
        conn.execute("ALTER TABLE companies ADD COLUMN short_name TEXT DEFAULT ''")
        conn.execute("ALTER TABLE companies ADD COLUMN short_name_source TEXT DEFAULT ''")
    conn.execute("INSERT INTO companies (id, name, booth_no) VALUES ('c1', '华为', 'B001')")
    conn.execute(
        "CREATE TABLE jobfair_events (id TEXT PRIMARY KEY, name TEXT, status TEXT)"
    )
    conn.execute("INSERT INTO jobfair_events VALUES ('e1', '测试场次', 'open')")
    conn.execute(
        "CREATE TABLE jobfair_event_companies (event_id TEXT, company_id TEXT)"
    )
    conn.execute("INSERT INTO jobfair_event_companies VALUES ('e1', 'c1')")
    conn.commit()
    conn.close()
    return db


def _columns(db: Path) -> set[str]:
    conn = sqlite3.connect(db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)")}
    conn.close()
    return cols


def _run_script(m, argv_tail):
    import sys
    argv = sys.argv
    sys.argv = ["backfill", *argv_tail]
    try:
        return m.main()
    finally:
        sys.argv = argv


def test_dry_run_does_not_add_columns(tmp_path_real, capsys):
    m = _load_script()
    db = _make_db(tmp_path_real, with_short_cols=False)
    code = _run_script(m, [
        "--event-id", "e1", "--db", str(db), "--dry-run", "--limit", "10",
    ])
    assert code == 0, capsys.readouterr().out
    # dry-run 不得给只读预览带来 schema 副作用
    assert _columns(db) == {"id", "name", "booth_no", "created_at"}
    out = capsys.readouterr().out
    assert "[dry-run]" in out  # 缺列提示可见


def test_real_run_adds_columns(tmp_path_real, capsys):
    m = _load_script()
    db = _make_db(tmp_path_real, with_short_cols=False)
    # 无 QCC/DEEPSEEK key：企业进管道但被跳过，列仍应补上
    code = _run_script(m, ["--event-id", "e1", "--db", str(db), "--limit", "10"])
    assert code == 0, capsys.readouterr().out
    cols = _columns(db)
    assert "short_name" in cols and "short_name_source" in cols
