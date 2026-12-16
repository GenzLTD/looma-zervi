"""
App configuration routes（US3 agc-release-readiness：招聘会专区远程开关）。

Endpoints (blueprint url_prefix="/v1/app-config"):
  GET  /v1/app-config/jobfair  - 公开无鉴权；读 app_config 键 `jobfair_zone`
  PUT  /v1/app-config/jobfair  - require_auth + admin；写入 JSON 值与 updated_at

Fail-safe 语义（客户端 GamePage 专区渲染对齐）：
  * 无配置行 / 值损坏 / 解析失败 → GET 一律返回 enabled=false 默认对象；
  * 客户端拉取失败/超时同样不渲染专区 —— 服务端与客户端双侧兜底，默认隐藏。
"""
import json
import logging
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, g, current_app

from src.thomas_core.auth.decorators import require_auth

logger = logging.getLogger(__name__)

app_config_bp = Blueprint("app_config", __name__)

JOBFAIR_CONFIG_KEY = "jobfair_zone"


def _get_db():
    return current_app._db


def _require_admin():
    """Check that the current user is an admin; return error response or None."""
    if g.get("user_role") != "admin":
        return jsonify(error="forbidden", message="admin only"), 403
    return None


def _load_jobfair_config() -> dict | None:
    """读 app_config.jobfair_zone 并解析 JSON；无行/损坏返回 None。"""
    db = _get_db()
    if db is None:
        return None
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT value FROM app_config WHERE key = ?", (JOBFAIR_CONFIG_KEY,)
        ).fetchone()
    if not row:
        return None
    try:
        value = json.loads(row["value"])
    except (TypeError, ValueError):
        logger.warning("[app_config] %s value is not valid JSON, treating as unset", JOBFAIR_CONFIG_KEY)
        return None
    return value if isinstance(value, dict) else None


@app_config_bp.route("/app-config/jobfair", methods=["GET"])
def get_jobfair_config():
    """公开读取招聘会专区开关；fail-safe：无配置 → enabled=false。"""
    data = _load_jobfair_config() or {}
    return jsonify(
        enabled=data.get("enabled") is True,
        title=str(data.get("title") or ""),
        subtitle=str(data.get("subtitle") or ""),
        updated_at=str(data.get("updated_at") or ""),
    )


@app_config_bp.route("/app-config/jobfair", methods=["PUT"])
@require_auth
def put_jobfair_config():
    """admin 写入招聘会专区配置（enabled 必填布尔；title/subtitle 可选）。"""
    err = _require_admin()
    if err:
        return err

    body = request.get_json(silent=True) or {}
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify(error="bad_request", message="enabled 必填且需为布尔值"), 400

    config = {
        "enabled": enabled,
        "title": str(body.get("title") or "").strip(),
        "subtitle": str(body.get("subtitle") or "").strip(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    db = _get_db()
    if db is None:
        return jsonify(error="server_error", message="database unavailable"), 500
    try:
        with db.get_conn() as conn:
            conn.execute(
                """INSERT INTO app_config (key, value, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET
                     value = excluded.value,
                     updated_at = excluded.updated_at""",
                (
                    JOBFAIR_CONFIG_KEY,
                    json.dumps(config, ensure_ascii=False),
                    config["updated_at"],
                ),
            )
    except Exception as e:
        logger.exception("[app_config] persist %s failed: %s", JOBFAIR_CONFIG_KEY, e)
        return jsonify(error="server_error", message="failed to save config"), 500

    logger.info(
        "[app_config] admin %s updated %s → enabled=%s",
        g.user_id, JOBFAIR_CONFIG_KEY, enabled,
    )
    return jsonify(config)
