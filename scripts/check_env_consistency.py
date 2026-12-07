#!/usr/bin/env python3
"""looma 配置一致性探针（只读，不改任何配置）。

背景：同一套后端服务 106 真机（境内）与终端机/海外站，`DEPLOY_REGION`
等 env 曾被多处按不同默认值解释（owner 复核 §15）。本探针在四组
DEPLOY_REGION 取值下核对「LLM 合规策略 / 岗位区域 / 计费区域 / 核进程」
是否同源，并静态检查 compose 不再覆盖 backend/.env。

用法（仓库根或任意 cwd 均可）::

    python scripts/check_env_consistency.py            # 人读报告
    python scripts/check_env_consistency.py --json     # JSON 输出
    python scripts/check_env_consistency.py --strict   # WARN 也算失败

退出码：0 = 全部 PASS；1 = 存在 FAIL（--strict 下 WARN 亦失败）。
探针只读环境变量与文件，不写 .env、不连数据库、不发网络请求。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env", override=True)

from src.config import (  # noqa: E402
    Config,
    _refresh_config,
    deploy_region,
    is_overseas_region,
    llm_policy_baseline,
    llm_policy_violations,
    resolve_llm_provider_order,
)
from src.thomas_core.config import CoreConfig  # noqa: E402
from src.payment.plans import resolve_region  # noqa: E402

# DEPLOY_REGION 取值 → 期望的语义。缺失按境内 CN（全链统一真相源）。
EXPECTED = {
    None: {"region": "CN", "overseas": False, "llm": "deepseek,ollama", "bill_zh": "CN"},
    "CN": {"region": "CN", "overseas": False, "llm": "deepseek,ollama", "bill_zh": "CN"},
    "SG": {"region": "SG", "overseas": True, "llm": "openai,ollama", "bill_zh": "US"},
    "US": {"region": "US", "overseas": True, "llm": "openai,ollama", "bill_zh": "US"},
}
SCENARIOS = list(EXPECTED)


def _set_region(code: str | None) -> None:
    if code is None:
        os.environ.pop("DEPLOY_REGION", None)
    else:
        os.environ["DEPLOY_REGION"] = code
    # 显式 LLM_PROVIDER_ORDER 会掩盖区域策略，探针统一走区域基线
    os.environ.pop("LLM_PROVIDER_ORDER", None)
    _refresh_config()
    CoreConfig.refresh()


def check_region_scenarios() -> tuple[list[dict], bool]:
    rows: list[dict] = []
    ok = True
    for code in SCENARIOS:
        _set_region(code)
        exp = EXPECTED[code]
        region = deploy_region()
        order = resolve_llm_provider_order()
        core_order = CoreConfig.LLM_PROVIDER_ORDER
        overseas = is_overseas_region()
        bill = resolve_region(None, "zh-CN,zh;q=0.9")
        violations = llm_policy_violations(order)
        checks = {
            "deploy_region": region == exp["region"],
            "config_region": Config.DEPLOY_REGION == exp["region"],
            "llm_order": order == exp["llm"],
            "core_llm_parity": core_order == order,
            "overseas_flag": overseas == exp["overseas"],
            "billing_zh": bill == exp["bill_zh"],
            "no_cross_region_llm": violations == [],
        }
        passed = all(checks.values())
        ok = ok and passed
        rows.append({
            "scenario": code or "(unset)",
            "result": "PASS" if passed else "FAIL",
            "values": {
                "region": region, "llm_order": order, "core_llm_order": core_order,
                "overseas": overseas, "billing_zh": bill,
            },
            "failed_checks": [k for k, v in checks.items() if not v],
        })
    return rows, ok


def check_compose_override() -> tuple[dict, bool]:
    compose = REPO / "docker" / "docker-compose.yml"
    active_lines = [
        line for line in compose.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ] if compose.exists() else []
    overrides = [line for line in active_lines if line.strip().startswith("- DEPLOY_REGION=")]
    bad = bool(overrides)
    return {
        "name": "compose_env_override",
        "result": "FAIL" if bad else "PASS",
        "detail": (
            f"docker-compose.yml environment 仍覆盖 DEPLOY_REGION: {overrides}"
            if bad else "DEPLOY_REGION 由 backend/.env 单一提供"
        ),
    }, not bad


def check_payment_stub() -> dict:
    _set_region(None)
    flask_env = os.getenv("FLASK_ENV", "development").lower()
    stub = os.getenv("PAYMENT_STUB_MODE", "true").lower() == "true"
    if flask_env == "production" and stub:
        return {
            "name": "payment_stub_in_production", "result": "WARN",
            "detail": "FLASK_ENV=production 且 PAYMENT_STUB_MODE=true：真实支付走桩，请显式设 false",
        }
    return {
        "name": "payment_stub_in_production", "result": "PASS",
        "detail": f"FLASK_ENV={flask_env}, PAYMENT_STUB_MODE={'true' if stub else 'false'}",
    }


def check_db_path() -> dict:
    raw = os.getenv("DATABASE_PATH", "data/looma.db")
    resolved = Path(raw)
    if not resolved.is_absolute():
        resolved = (BACKEND / raw).resolve()
    return {
        "name": "database_path", "result": "PASS",
        "detail": f"DATABASE_PATH={raw} → {resolved}（相对路径以 backend/ 为基准解析）",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--strict", action="store_true", help="WARN 也算失败")
    args = parser.parse_args()

    rows, region_ok = check_region_scenarios()
    compose, compose_ok = check_compose_override()
    stub = check_payment_stub()
    db = check_db_path()

    has_fail = not (region_ok and compose_ok)
    has_warn = stub["result"] == "WARN"
    exit_code = 1 if has_fail or (args.strict and has_warn) else 0

    report = {
        "exit_code": exit_code,
        "region_scenarios": rows,
        "static_checks": [compose, stub, db],
        "summary": {
            "fail": has_fail, "warn": has_warn,
            "scenarios_passed": sum(1 for r in rows if r["result"] == "PASS"),
            "scenarios_total": len(rows),
        },
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return exit_code

    print("=== looma 配置一致性探针 ===")
    print(f"{'场景':<10} {'结果':<6} {'区域':<5} {'LLM':<18} {'核LLM':<18} {'海外':<6} {'计费(zh)':<8} 失败项")
    for r in rows:
        v = r["values"]
        print(
            f"{r['scenario']:<10} {r['result']:<6} {v['region']:<5} {v['llm_order']:<18} "
            f"{v['core_llm_order']:<18} {str(v['overseas']):<6} {v['billing_zh']:<8} "
            f"{','.join(r['failed_checks']) or '-'}"
        )
    print("\n=== 静态检查 ===")
    for c in [compose, stub, db]:
        print(f"[{c['result']}] {c['name']}: {c['detail']}")
    print(
        f"\n结论: {report['summary']['scenarios_passed']}/{report['summary']['scenarios_total']} "
        f"场景 PASS；fail={has_fail}, warn={has_warn} → exit {exit_code}"
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
