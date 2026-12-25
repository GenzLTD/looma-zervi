"""诗词主题预设与「补主题」活动配置。

主题是受控词表：admin 标注与用户征集共用同一份枚举，避免自由文本把
筛选和统计打散。活动配置存 app_config.poetry_theme_campaign（JSON），
缺省关闭（fail-safe）。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

POETRY_THEMES = (
    "山水田园",
    "边塞征战",
    "思乡怀人",
    "送别赠友",
    "咏史怀古",
    "咏物言志",
    "爱情闺怨",
    "羁旅愁思",
    "人生哲理",
    "爱国忧民",
    "节日时令",
    "隐逸闲适",
    "咏春惜春",
    "悲秋伤怀",
    "悼亡追思",
    "讽喻现实",
    "游仙梦境",
    "读书劝学",
    "亲情天伦",
    "其他",
)
THEME_SET = frozenset(POETRY_THEMES)

CAMPAIGN_CONFIG_KEY = "poetry_theme_campaign"
DEFAULT_CAMPAIGN = {
    "enabled": False,
    "title": "为诗词补上主题",
    "subtitle": "从主题标签开始，帮每一首诗找到它的位置。",
    "ends_at": "",
    "updated_at": "",
}


def normalize_theme(raw: object) -> str:
    """Trim and collapse internal whitespace; empty string means unset."""
    return " ".join(str(raw or "").split())


def is_valid_theme(raw: object) -> bool:
    return normalize_theme(raw) in THEME_SET


def load_campaign(conn) -> dict:
    """Read campaign config from app_config; missing/invalid → defaults."""
    data = dict(DEFAULT_CAMPAIGN)
    row = conn.execute(
        "SELECT value FROM app_config WHERE key = ?", (CAMPAIGN_CONFIG_KEY,)
    ).fetchone()
    if not row or not row["value"]:
        return data
    try:
        parsed = json.loads(row["value"])
    except (TypeError, ValueError):
        return data
    if not isinstance(parsed, dict):
        return data
    if isinstance(parsed.get("enabled"), bool):
        data["enabled"] = parsed["enabled"]
    for key in ("title", "subtitle", "ends_at", "updated_at"):
        if isinstance(parsed.get(key), str):
            data[key] = parsed[key]
    return data


def save_campaign(conn, config: dict) -> dict:
    """Persist campaign config into app_config and return the saved object."""
    saved = {
        "enabled": bool(config.get("enabled")),
        "title": str(config.get("title") or "").strip()[:80],
        "subtitle": str(config.get("subtitle") or "").strip()[:240],
        "ends_at": str(config.get("ends_at") or "").strip()[:40],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    conn.execute(
        """INSERT INTO app_config (key, value, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET
             value = excluded.value,
             updated_at = excluded.updated_at""",
        (
            CAMPAIGN_CONFIG_KEY,
            json.dumps(saved, ensure_ascii=False),
            saved["updated_at"],
        ),
    )
    return saved


def campaign_is_active(config: dict, now: datetime | None = None) -> bool:
    """Enabled and not past ends_at (ISO-8601, naive treated as UTC)."""
    if not config.get("enabled"):
        return False
    ends_at = str(config.get("ends_at") or "").strip()
    if not ends_at:
        return True
    try:
        deadline = datetime.fromisoformat(ends_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) <= deadline


def campaign_progress(conn) -> dict:
    """Aggregate counts for campaign banner and admin summary."""
    total = conn.execute("SELECT COUNT(*) AS cnt FROM poems").fetchone()["cnt"]
    themed = conn.execute(
        "SELECT COUNT(*) AS cnt FROM poems WHERE TRIM(theme) != ''"
    ).fetchone()["cnt"]
    pending = conn.execute(
        "SELECT COUNT(*) AS cnt FROM poetry_theme_suggestions WHERE status = 'pending'"
    ).fetchone()["cnt"]
    approved = conn.execute(
        "SELECT COUNT(*) AS cnt FROM poetry_theme_suggestions WHERE status = 'approved'"
    ).fetchone()["cnt"]
    rejected = conn.execute(
        "SELECT COUNT(*) AS cnt FROM poetry_theme_suggestions WHERE status = 'rejected'"
    ).fetchone()["cnt"]
    contributors = conn.execute(
        "SELECT COUNT(DISTINCT user_id) AS cnt FROM poetry_theme_suggestions"
    ).fetchone()["cnt"]
    return {
        "total": total,
        "themed": themed,
        "missing": total - themed,
        "pending_suggestions": pending,
        "approved_suggestions": approved,
        "rejected_suggestions": rejected,
        "contributors": contributors,
    }
