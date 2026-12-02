"""
Favorite routes blueprint (jobfair-ui-alignment T026).
Ownership: szbenyx

收藏（对标 705/706）：POST 幂等切换 + GET 列表（fav_type 过滤）。

Endpoints (blueprint url_prefix="/v1/favorites"):
  POST /          - 收藏/取消收藏（幂等切换，UNIQUE(user_id, fav_type, target_id) 防重复）
                    Body: {fav_type: job|company, target_id}
                    Returns: {favorited: bool, fav_type, target_id}
  GET /           - 我的收藏列表（?fav_type=job|company 可选过滤）
                    Returns: {favorites: [{id, fav_type, target_id, title, subtitle,
                                           created_at}], total}
                    title/subtitle 由岗位/企业数据源富化（岗位：持久化岗位 + Mock；
                    企业：companies 表）。
"""
import logging
import uuid

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.favorite")
favorite_bp = Blueprint("favorite", __name__)

_FAV_TYPES = ("job", "company")


def _db():
    """Local DatabaseManager（沿 online_resume_routes 模式）。"""
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _job_title(target_id: str) -> tuple[str, str]:
    """岗位标题富化：持久化岗位 / Mock 岗位；返回 (title, subtitle=company)。"""
    try:
        from src.api.routes.jobs_routes import _get_persisted_jobs, _fallback_jobs

        jobs = _get_persisted_jobs() or _fallback_jobs()
        for job in jobs:
            if str(job.get("id")) == target_id:
                return str(job.get("title") or "岗位"), str(job.get("company") or "")
    except Exception as e:
        logger.warning("favorite job title enrich failed: %s", e)
    return "岗位", ""


def _company_title(target_id: str) -> tuple[str, str]:
    """企业标题富化：companies 表；返回 (name, subtitle=booth_no)。"""
    try:
        db = _db()
        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT name, booth_no FROM companies WHERE id = ?", (target_id,)
            ).fetchone()
        if row:
            return str(row["name"] or "企业"), str(row["booth_no"] or "")
    except Exception as e:
        logger.warning("favorite company title enrich failed: %s", e)
    return "企业", ""


@favorite_bp.route("/", methods=["POST"], strict_slashes=False)
@require_auth
@require_consent("jobseeker_core")
def toggle_favorite():
    """收藏/取消收藏（幂等切换）：存在则删（取消），不存在则插（收藏）。"""
    data = request.get_json(silent=True) or {}
    fav_type = str(data.get("fav_type") or "").strip()
    target_id = str(data.get("target_id") or "").strip()

    if fav_type not in _FAV_TYPES:
        return jsonify(error="bad_request", message="fav_type 必须为 job 或 company"), 400
    if not target_id:
        return jsonify(error="bad_request", message="target_id 不能为空"), 400

    user_id = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            existing = conn.execute(
                "SELECT id FROM favorites WHERE user_id = ? AND fav_type = ? AND target_id = ?",
                (user_id, fav_type, target_id),
            ).fetchone()
            if existing:
                conn.execute("DELETE FROM favorites WHERE id = ?", (existing["id"],))
                favorited = False
            else:
                conn.execute(
                    """INSERT INTO favorites (id, user_id, fav_type, target_id)
                       VALUES (?, ?, ?, ?)""",
                    (str(uuid.uuid4()), user_id, fav_type, target_id),
                )
                favorited = True
    except Exception as e:
        logger.error("favorite toggle failed: %s", e)
        return jsonify(error="db_error", message="收藏操作失败"), 500

    logger.info("favorite toggled user=%s %s/%s favorited=%s", user_id, fav_type, target_id, favorited)
    return jsonify(favorited=favorited, fav_type=fav_type, target_id=target_id)


@favorite_bp.route("/", methods=["GET"], strict_slashes=False)
@require_auth
@require_consent("jobseeker_core")
def list_favorites():
    """我的收藏列表（fav_type 可选过滤，倒序）。"""
    fav_type = (request.args.get("fav_type") or "").strip()
    if fav_type and fav_type not in _FAV_TYPES:
        return jsonify(error="bad_request", message="fav_type 必须为 job 或 company"), 400

    user_id = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            if fav_type:
                rows = conn.execute(
                    """SELECT id, fav_type, target_id, created_at FROM favorites
                       WHERE user_id = ? AND fav_type = ?
                       ORDER BY created_at DESC LIMIT 100""",
                    (user_id, fav_type),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, fav_type, target_id, created_at FROM favorites
                       WHERE user_id = ?
                       ORDER BY created_at DESC LIMIT 100""",
                    (user_id,),
                ).fetchall()
    except Exception as e:
        logger.error("favorite list failed: %s", e)
        return jsonify(error="db_error", message="收藏列表读取失败"), 500

    favorites = []
    for r in rows:
        title, subtitle = ("", "")
        if r["fav_type"] == "job":
            title, subtitle = _job_title(str(r["target_id"]))
        elif r["fav_type"] == "company":
            title, subtitle = _company_title(str(r["target_id"]))
        favorites.append({
            "id": str(r["id"]),
            "fav_type": str(r["fav_type"]),
            "target_id": str(r["target_id"]),
            "title": title,
            "subtitle": subtitle,
            "created_at": str(r["created_at"] or ""),
        })

    return jsonify(favorites=favorites, total=len(favorites))
