"""G-P2 外部行为信号：IDE（Cursor）会话密度 → external_signal 时间线事件。

契约（backend/contracts/timeline.v1.json）：
- event_kind=external_signal 属 phase1_stub —— 需显式开启
  （EXTERNAL_SIGNAL_ENABLED，默认 false；手动 /v1/timeline/events 不接受此 kind）
- source_system=external、signal_quality=external、weight_role=evidence
- confidence 低于自评（manual self_report=0.45，external 取 0.4）
- 幂等键 (user_id, source_system, source_ref, event_kind)：
  同一周重复导入只更新 payload，不产生重复事件

纪律（联合计划 G-P2 第 5 步）：
- 只记周级计数信号：会话数、轮次数、活跃天数、项目数
- 不接收、不存储任何对话原文；payload 过 sanitize_payload 禁写键检查
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from typing import Any

from src.timeline.events import record_timeline_event

logger = logging.getLogger("looma.timeline.external")

# external 置信度必须低于自评（manual self_report=0.45）
EXTERNAL_CONFIDENCE = 0.4

# bridge 单次最多接受的会话元数据条数（防误传整段对话）；超限拒绝而非截断
MAX_BRIDGE_SESSIONS = 5000

_TRUTHY = ("1", "true", "yes", "on")


def _as_bool(value: Any) -> bool:
    """把配置值规整为布尔；字符串走白名单，"false"/"0"/"no" 不算开启。

    config 里可能被塞进字符串（from_mapping/env 加载器未转型），
    直接 bool("false") 会误判为开，这里统一走白名单解析。
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in _TRUTHY


def external_signal_enabled() -> bool:
    """显式开启才放行；应用上下文优先，脚本上下文回退环境变量。"""
    try:
        from flask import current_app

        return _as_bool(current_app.config.get("EXTERNAL_SIGNAL_ENABLED"))
    except RuntimeError:
        return _as_bool(os.getenv("EXTERNAL_SIGNAL_ENABLED"))


def _week_start(d: date) -> str:
    """ISO 周一作为该周锚点，返回 YYYY-MM-DD。"""
    monday = d - timedelta(days=d.weekday())
    return monday.isoformat()


def aggregate_sessions_by_week(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把会话元数据按 ISO 周聚合为行为密度信号。

    输入元素仅消费三个键（其余一律忽略，不落对话原文）：
      - timestamp / first_timestamp：ISO 时间串
      - turn_count：对话轮次
      - project：项目标识（只用于去重计数，不存值）

    无有效时间戳的会话跳过。输出按周升序：
      {week_start, sessions_count, turns_count, active_days, projects_count,
       first_at, last_at}
    """
    weeks: dict[str, dict[str, Any]] = {}
    for s in sessions or []:
        raw_ts = str(s.get("timestamp") or s.get("first_timestamp") or "").strip()
        if not raw_ts:
            continue
        try:
            ts = datetime.fromisoformat(raw_ts)
        except ValueError:
            continue

        week_key = _week_start(ts.date())
        bucket = weeks.setdefault(
            week_key,
            {
                "week_start": week_key,
                "sessions_count": 0,
                "turns_count": 0,
                "active_days": set(),
                "projects": set(),
                "first_at": raw_ts,
                "last_at": raw_ts,
            },
        )
        try:
            turns = int(s.get("turn_count") or 0)
        except (TypeError, ValueError):
            turns = 0
        bucket["sessions_count"] += 1
        bucket["turns_count"] += turns
        bucket["active_days"].add(ts.date().isoformat())
        project = str(s.get("project") or "").strip()
        if project:
            bucket["projects"].add(project)
        if raw_ts < bucket["first_at"]:
            bucket["first_at"] = raw_ts
        if raw_ts > bucket["last_at"]:
            bucket["last_at"] = raw_ts

    out: list[dict[str, Any]] = []
    for key in sorted(weeks):
        b = weeks[key]
        out.append(
            {
                "week_start": b["week_start"],
                "sessions_count": b["sessions_count"],
                "turns_count": b["turns_count"],
                "active_days": len(b["active_days"]),
                "projects_count": len(b["projects"]),
                "first_at": b["first_at"],
                "last_at": b["last_at"],
            }
        )
    return out


def record_external_week_density(
    db,
    user_id: str,
    week: dict[str, Any],
    *,
    tool: str = "cursor",
) -> dict | None:
    """把一周的密度信号写成 external_signal 事件（幂等，按周 upsert）。"""
    if not external_signal_enabled():
        return None

    week_start = str(week.get("week_start") or "").strip()
    if not week_start:
        return None
    sessions_count = int(week.get("sessions_count") or 0)
    turns_count = int(week.get("turns_count") or 0)
    active_days = int(week.get("active_days") or 0)
    projects_count = int(week.get("projects_count") or 0)

    row = record_timeline_event(
        db,
        user_id,
        "external_signal",
        "external",
        source_ref=f"{tool}_week_{week_start}",
        title=f"外部行为信号 · {week_start} 那周",
        summary=(
            f"{tool} 会话 {sessions_count} 个、{turns_count} 轮对话、"
            f"{active_days} 天活跃（{projects_count} 个项目）"
        ),
        payload={
            "tool": tool,
            "week_start": week_start,
            "sessions_count": sessions_count,
            "turns_count": turns_count,
            "active_days": active_days,
            "projects_count": projects_count,
        },
        signal_quality="external",
        confidence=EXTERNAL_CONFIDENCE,
        weight_role="evidence",
        visibility="private",
        occurred_at=f"{week_start}T00:00:00",
    )
    if row:
        logger.info(
            "external_signal written user=%s week=%s sessions=%s turns=%s",
            user_id, week_start, sessions_count, turns_count,
        )
    return row


def import_external_weeks(
    db,
    user_id: str,
    weeks: list[dict[str, Any]],
    *,
    tool: str = "cursor",
) -> int:
    """按周批量写入；返回成功写入/更新的周数。"""
    written = 0
    for week in weeks or []:
        if record_external_week_density(db, user_id, week, tool=tool):
            written += 1
    return written
