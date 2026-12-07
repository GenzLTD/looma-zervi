"""环境一致性门禁（owner 复核 §15）：四组 DEPLOY_REGION 下全链同源。

锁死三件事：
1. 缺失 DEPLOY_REGION 时 LLM / 岗位 / 计费一律按境内 CN，不再各取默认；
2. 核进程 CoreConfig 的 LLM_PROVIDER_ORDER 与宿主 Config 同值（区域基线也一致）；
3. compose 不再用 ${DEPLOY_REGION:-CN} 覆盖 backend/.env 这一唯一真相源。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.config import (
    Config,
    _refresh_config,
    deploy_region,
    is_overseas_region,
    llm_policy_baseline,
    llm_policy_violations,
    resolve_llm_provider_order,
)
from src.thomas_core.config import CoreConfig
from src.payment.plans import resolve_region

SCENARIOS = [
    (None, "CN", False, "deepseek,ollama", "CN"),
    ("CN", "CN", False, "deepseek,ollama", "CN"),
    ("SG", "SG", True, "openai,ollama", "US"),
    ("US", "US", True, "openai,ollama", "US"),
]


@pytest.fixture
def region_env(monkeypatch):
    def set_region(code):
        if code is None:
            monkeypatch.delenv("DEPLOY_REGION", raising=False)
        else:
            monkeypatch.setenv("DEPLOY_REGION", code)
        monkeypatch.delenv("LLM_PROVIDER_ORDER", raising=False)
        _refresh_config()
        CoreConfig.refresh()
    return set_region


@pytest.mark.parametrize("code,exp_region,exp_overseas,exp_llm,exp_bill", SCENARIOS)
def test_region_chain_consistent(region_env, code, exp_region, exp_overseas, exp_llm, exp_bill):
    region_env(code)
    assert deploy_region() == exp_region
    assert Config.DEPLOY_REGION == exp_region
    assert is_overseas_region() is exp_overseas
    assert llm_policy_baseline() == exp_llm
    assert resolve_llm_provider_order() == exp_llm
    assert CoreConfig.LLM_PROVIDER_ORDER == exp_llm, "核进程 LLM 顺序与宿主漂移"
    assert llm_policy_violations(resolve_llm_provider_order()) == []
    assert resolve_region(None, "zh-CN,zh;q=0.9") == exp_bill


def test_explicit_llm_order_still_wins(region_env):
    """显式 LLM_PROVIDER_ORDER 优先于区域基线（合规告警仍照常给出）。"""
    region_env("SG")
    os.environ["LLM_PROVIDER_ORDER"] = "deepseek,ollama"
    _refresh_config()
    CoreConfig.refresh()
    assert resolve_llm_provider_order() == "deepseek,ollama"
    assert CoreConfig.LLM_PROVIDER_ORDER == "deepseek,ollama"
    assert "deepseek" in llm_policy_violations(resolve_llm_provider_order())


def test_jobs_overseas_predicate_uses_shared_source(region_env):
    """岗位 fixtures 的区域判定与 LLM 同源：缺失不再跳过国内岗位。"""
    from src.api.routes.jobs_routes import _is_overseas_deploy
    from src.app import create_app

    region_env(None)
    app = create_app("testing")
    with app.app_context():
        assert _is_overseas_deploy() is False, "缺失 DEPLOY_REGION 不应跳过国内演示岗位"


def test_compose_does_not_override_env_file():
    """检查 environment 段没有用插值覆盖 DEPLOY_REGION（注释不算）。"""
    compose = Path(__file__).resolve().parents[2] / "docker" / "docker-compose.yml"
    active = [
        line for line in compose.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    overrides = [
        line for line in active
        if line.strip().startswith("- DEPLOY_REGION=")
    ]
    assert overrides == [], (
        f"compose environment 会覆盖 backend/.env 这一唯一真相源: {overrides}"
    )


@pytest.fixture(autouse=True)
def _restore_after(monkeypatch):
    """测试改 env 后把类属性拉回，避免污染同进程后续用例。"""
    yield
    if "DEPLOY_REGION" in os.environ:
        monkeypatch.delenv("DEPLOY_REGION", raising=False)
    monkeypatch.delenv("LLM_PROVIDER_ORDER", raising=False)
    _refresh_config()
    CoreConfig.refresh()
