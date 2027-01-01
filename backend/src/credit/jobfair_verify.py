"""招聘会企业主体甄别 — 复用 QCC（企查查）官方链路，不另接一套。

使用约束（与产品约定一致，调用方为 jobs_routes 的招聘会场景）：
- 只在 JOBFAIR_ENABLED 打开且调用方点名招聘会场景时使用；
- 「主体已核实」= QCC 返回统一社会信用代码非空，且登记状态在营；
- QCC 查不到或不可用 → 一律未核实。这里不走 /v1/credit/check-company
  的大模型估测兜底：大模型结果不能当作主体已核实，也不参与优先级；
- 不改写岗位对象，甄别结果仅作为独立标注返回给调用方。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Iterable

from src.credit.qcc_client import QccMcpError, check_company_credit

logger = logging.getLogger("looma.jobfair_verify")

# QCC 登记状态里视为「在营」的取值（正常经营状态集合）。
# 注意：QCC 实际返回形如 "存续（在营、开业、在册）" 的带括号长串，
# 判定必须用前缀匹配而非精确相等（2027-01-01 本地仿真实测 3/8 误杀）。
OPERATING_STATUSES = ("存续", "在业", "在营", "开业", "正常")

_VERIFY_CACHE_TTL_OK = 24 * 3600  # 已核实结果缓存 24h（与 credit 路由一致）
_VERIFY_CACHE_TTL_FAIL = 10 * 60  # 未核实/失败缓存 10min，避免打爆 QCC
# 缓存容量要盖住参会企业总量（106 为 929 家），否则缓存互斥淘汰会让同一批企业
# 反复外呼，列表永远快不起来。
_VERIFY_CACHE_MAX = int(os.getenv("JOBFAIR_VERIFY_CACHE_MAX", "2048") or 2048)
# 单次请求最多甄别的新企业数。单家实测 0.18~0.88s，默认 6 家把首屏压在 ~2s 内；
# 池子大的场景靠缓存逐轮补齐，不想等外呼的请求走 allow_network=False 只读缓存。
_MAX_VERIFY_PER_CALL = int(os.getenv("JOBFAIR_VERIFY_PER_CALL", "6") or 6)

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

_UNVERIFIED = {"verified": False, "source": "unavailable", "credit_code": "", "status": ""}


def _cache_get(name: str) -> dict | None:
    entry = _cache.get(name)
    if entry is None:
        return None
    ts, val = entry
    if time.time() - ts >= _VERIFY_CACHE_TTL_FAIL:
        # 失败结果 10 分钟过期；已核实结果同条目活 24h（TTL 按写入时定性取）。
        if not val.get("verified") or time.time() - ts >= _VERIFY_CACHE_TTL_OK:
            del _cache[name]
            return None
    _cache_move_to_end(name)
    return val


def _cache_move_to_end(name: str) -> None:
    val = _cache.pop(name)
    _cache[name] = val


def _cache_set(name: str, result: dict) -> None:
    if name in _cache:
        _cache_move_to_end(name)
    _cache[name] = (time.time(), result)
    while len(_cache) > _VERIFY_CACHE_MAX:
        oldest = next(iter(_cache))
        del _cache[oldest]


def _verify_one(company_name: str) -> dict:
    """单企业甄别。任何失败都返回未核实，绝不打断招聘会列表。"""
    try:
        report = check_company_credit(
            company_name=company_name,
            include_risk=False,
            include_operation=False,
            include_executives=False,
        )
    except QccMcpError as e:
        logger.warning("[jobfair-verify] QCC unavailable for '%s': %s", company_name, e)
        return dict(_UNVERIFIED)
    except Exception as e:  # 甄别失败绝不冒泡到招聘会主流程
        logger.warning("[jobfair-verify] unexpected for '%s': %s", company_name, e)
        return dict(_UNVERIFIED)

    info = report.company
    credit_code = (info.credit_code or "").strip()
    status = (info.status or "").strip()
    if not (info.company_name or "").strip() or not credit_code:
        return {"verified": False, "source": "not_found", "credit_code": "", "status": status}
    if not status.startswith(OPERATING_STATUSES):
        return {"verified": False, "source": "status_not_operating", "credit_code": credit_code, "status": status}
    return {"verified": True, "source": "qcc", "credit_code": credit_code, "status": status}


def verify_companies_for_jobfair(
    company_names: Iterable[str], allow_network: bool = True
) -> dict[str, dict]:
    """批量甄别企业主体。

    返回 {company_name: {verified, source, credit_code, status}}。
    单次最多甄别 _MAX_VERIFY_PER_CALL 家新企业，其余标记 skipped，
    下一轮请求（缓存未命中时）继续补齐。

    allow_network=False：只读缓存，不发起任何 QCC 外呼，未命中的企业直接标
    skipped。招聘会列表按「已登录 + 已授权 + 有在线简历」放行实时甄别，
    其余请求走这条只读路径，避免把付费数据源当公共接口、也避免列表等外呼。
    """
    results: dict[str, dict] = {}
    pending: list[str] = []
    with _lock:
        for raw in company_names:
            name = (raw or "").strip()
            if not name or name in results:
                continue
            cached = _cache_get(name)
            if cached is not None:
                results[name] = cached
            else:
                pending.append(name)

    if allow_network:
        for name in pending[:_MAX_VERIFY_PER_CALL]:
            result = _verify_one(name)
            with _lock:
                _cache_set(name, result)
            results[name] = result
        pending = pending[_MAX_VERIFY_PER_CALL:]

    for name in pending:
        results[name] = {"verified": False, "source": "skipped", "credit_code": "", "status": ""}
    return results


def reset_verify_cache() -> None:
    """测试辅助：清空甄别缓存。"""
    with _lock:
        _cache.clear()
