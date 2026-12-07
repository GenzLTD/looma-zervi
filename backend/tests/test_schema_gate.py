# -*- coding: utf-8 -*-
"""Regression: deploy-106 的 schema 门禁必须对本仓 DDL 全绿。

历史上 EXPECT_TABLES 固定在 64，jobfair / derived_profiles 合法加表后
把 PIN 守卫卡成 FAIL，导致 deploy job 被 skip。门禁改为显式 product
表集后，本测试保证 DDL 演进与守门期望同步。
"""
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_schema_gate_passes_for_current_ddl():
    result = subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "validate_schema_gate.py")],
        cwd=str(BACKEND),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verdict: PASS" in result.stdout, result.stdout
    assert "missing=[] extra=[]" in result.stdout, result.stdout
