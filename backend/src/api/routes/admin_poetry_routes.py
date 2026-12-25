"""Admin poetry theme repair + campaign review routes.

Blueprint url_prefix="/v1" (registered in app.py):
  GET   /v1/admin/poetry/theme-summary
  GET   /v1/admin/poetry/poems?missing_theme=1&q=&page=&page_size=
  PATCH /v1/admin/poetry/poems/<id>                {theme}
  GET   /v1/admin/poetry/theme-suggestions?status=&page=&page_size=
  POST  /v1/admin/poetry/theme-suggestions/<id>/approve
  POST  /v1/admin/poetry/theme-suggestions/<id>/reject
  GET   /v1/admin/poetry/theme-campaign
  PUT   /v1/admin/poetry/theme-campaign            {enabled,title,subtitle,ends_at}
"""
from __future__ import annotations

from datetime import datetime

from flask import Blueprint, current_app, g, jsonify, request

from src.thomas_core.auth.decorators import require_auth
from src.utils.poetry_themes import (
    POETRY_THEMES,
    campaign_is_active,
    campaign_progress,
    is_valid_theme,
    load_campaign,
    normalize_theme,
    save_campaign,
)

admin_poetry_bp = Blueprint("admin_poetry", __name__)


def _get_db():
    return current_app._db


def _require_admin():
    if g.get("user_role") != "admin":
        return jsonify(error="forbidden", message="admin only"), 403
    return None


def _int_arg(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def _campaign_out(conn) -> dict:
    config = load_campaign(conn)
    return {
        "enabled": bool(config.get("enabled")),
        "active": campaign_is_active(config),
        "title": config.get("title") or "",
        "subtitle": config.get("subtitle") or "",
        "ends_at": config.get("ends_at") or "",
        "updated_at": config.get("updated_at") or "",
    }


@admin_poetry_bp.route("/admin/poetry/theme-summary", methods=["GET"])
@require_auth
def admin_poetry_theme_summary():
    err = _require_admin()
    if err:
        return err

    with _get_db().get_conn() as conn:
        progress = campaign_progress(conn)
        distribution = [
            {"name": r["theme"], "count": r["cnt"]}
            for r in conn.execute(
                "SELECT theme, COUNT(*) AS cnt FROM poems "
                "WHERE TRIM(theme) != '' GROUP BY theme ORDER BY cnt DESC"
            ).fetchall()
        ]
        campaign = _campaign_out(conn)

    return jsonify(
        **progress,
        distribution=distribution,
        campaign=campaign,
        themes=list(POETRY_THEMES),
    )


@admin_poetry_bp.route("/admin/poetry/poems", methods=["GET"])
@require_auth
def admin_poetry_poems():
    err = _require_admin()
    if err:
        return err

    missing = str(request.args.get("missing_theme", "1")).lower() in ("1", "true", "yes")
    q = (request.args.get("q") or "").strip()
    page = _int_arg("page", 1, 1, 100000)
    page_size = _int_arg("page_size", 20, 1, 100)

    clauses = []
    params: list = []
    if missing:
        clauses.append("TRIM(p.theme) = ''")
    if q:
        clauses.append("(p.title LIKE ? OR p.author LIKE ? OR p.content LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with _get_db().get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM poems p {where_sql}", params
        ).fetchone()["cnt"]
        rows = conn.execute(
            f"""SELECT p.id, p.title, p.author, p.dynasty, p.theme,
                       SUBSTR(p.content, 1, 160) AS content_preview,
                       (SELECT COUNT(*) FROM poetry_theme_suggestions s
                        WHERE s.poem_id = p.id AND s.status = 'pending') AS suggestion_count
                FROM poems p
                {where_sql}
                ORDER BY p.id
                LIMIT ? OFFSET ?""",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()

    return jsonify(
        items=[dict(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@admin_poetry_bp.route("/admin/poetry/poems/<int:poem_id>", methods=["PATCH"])
@require_auth
def admin_poetry_update_poem(poem_id):
    err = _require_admin()
    if err:
        return err

    body = request.get_json(silent=True) or {}
    if "theme" not in body:
        return jsonify(error="bad_request", message="theme 必填（空字符串表示清空）"), 400
    theme = normalize_theme(body.get("theme"))
    if theme and not is_valid_theme(theme):
        return jsonify(
            error="invalid_theme",
            message="主题必须在预设词表内",
            themes=list(POETRY_THEMES),
        ), 400

    with _get_db().get_conn() as conn:
        poem = conn.execute(
            "SELECT id, title, author, dynasty, theme FROM poems WHERE id = ?",
            (poem_id,),
        ).fetchone()
        if not poem:
            return jsonify(error="not_found", message="诗词不存在"), 404

        conn.execute("UPDATE poems SET theme = ? WHERE id = ?", (theme, poem_id))
        if theme:
            # 人工定稿后，同题建议自动通过，其余待审建议驳回，避免队列残留。
            conn.execute(
                """UPDATE poetry_theme_suggestions
                   SET status = CASE WHEN theme = ? THEN 'approved' ELSE 'rejected' END,
                       reviewed_by = ?, reviewed_at = datetime('now'),
                       updated_at = datetime('now')
                   WHERE poem_id = ? AND status = 'pending'""",
                (theme, g.user_id, poem_id),
            )

    return jsonify(
        ok=True,
        poem={
            "id": poem_id,
            "title": poem["title"],
            "author": poem["author"],
            "dynasty": poem["dynasty"],
            "theme": theme,
        },
    )


@admin_poetry_bp.route("/admin/poetry/theme-suggestions", methods=["GET"])
@require_auth
def admin_poetry_theme_suggestions():
    err = _require_admin()
    if err:
        return err

    status = (request.args.get("status") or "pending").strip().lower()
    if status not in ("pending", "approved", "rejected", "all"):
        status = "pending"
    page = _int_arg("page", 1, 1, 100000)
    page_size = _int_arg("page_size", 20, 1, 100)

    where_sql = "" if status == "all" else "WHERE s.status = ?"
    params: list = [] if status == "all" else [status]

    with _get_db().get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM poetry_theme_suggestions s {where_sql}",
            params,
        ).fetchone()["cnt"]
        rows = conn.execute(
            f"""SELECT s.id, s.poem_id, s.user_id, s.theme, s.note, s.status,
                       s.created_at, s.reviewed_at, s.reviewed_by,
                       p.title AS poem_title, p.author AS poem_author,
                       p.dynasty AS poem_dynasty, p.theme AS poem_theme,
                       SUBSTR(p.content, 1, 160) AS content_preview,
                       u.email AS user_email, u.name AS user_name
                FROM poetry_theme_suggestions s
                JOIN poems p ON p.id = s.poem_id
                LEFT JOIN users u ON u.id = s.user_id
                {where_sql}
                ORDER BY CASE s.status WHEN 'pending' THEN 0 ELSE 1 END,
                         s.created_at DESC, s.id DESC
                LIMIT ? OFFSET ?""",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()

    return jsonify(
        items=[dict(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@admin_poetry_bp.route("/admin/poetry/theme-suggestions/<int:suggestion_id>/approve", methods=["POST"])
@require_auth
def admin_poetry_approve_suggestion(suggestion_id):
    err = _require_admin()
    if err:
        return err

    with _get_db().get_conn() as conn:
        row = conn.execute(
            """SELECT s.id, s.poem_id, s.theme, s.status, p.title
               FROM poetry_theme_suggestions s
               JOIN poems p ON p.id = s.poem_id
               WHERE s.id = ?""",
            (suggestion_id,),
        ).fetchone()
        if not row:
            return jsonify(error="not_found", message="征集记录不存在"), 404
        if row["status"] != "pending":
            return jsonify(error="already_reviewed", message="该征集已处理"), 409

        conn.execute(
            "UPDATE poems SET theme = ? WHERE id = ?", (row["theme"], row["poem_id"])
        )
        conn.execute(
            """UPDATE poetry_theme_suggestions
               SET status = 'approved', reviewed_by = ?,
                   reviewed_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ?""",
            (g.user_id, suggestion_id),
        )
        conn.execute(
            """UPDATE poetry_theme_suggestions
               SET status = 'rejected', reviewed_by = ?,
                   reviewed_at = datetime('now'), updated_at = datetime('now')
               WHERE poem_id = ? AND id != ? AND status = 'pending'""",
            (g.user_id, row["poem_id"], suggestion_id),
        )

    return jsonify(
        ok=True,
        suggestion_id=suggestion_id,
        poem_id=row["poem_id"],
        theme=row["theme"],
        poem_title=row["title"],
    )


@admin_poetry_bp.route("/admin/poetry/theme-suggestions/<int:suggestion_id>/reject", methods=["POST"])
@require_auth
def admin_poetry_reject_suggestion(suggestion_id):
    err = _require_admin()
    if err:
        return err

    with _get_db().get_conn() as conn:
        row = conn.execute(
            "SELECT id, status FROM poetry_theme_suggestions WHERE id = ?",
            (suggestion_id,),
        ).fetchone()
        if not row:
            return jsonify(error="not_found", message="征集记录不存在"), 404
        if row["status"] != "pending":
            return jsonify(error="already_reviewed", message="该征集已处理"), 409
        conn.execute(
            """UPDATE poetry_theme_suggestions
               SET status = 'rejected', reviewed_by = ?,
                   reviewed_at = datetime('now'), updated_at = datetime('now')
               WHERE id = ?""",
            (g.user_id, suggestion_id),
        )

    return jsonify(ok=True, suggestion_id=suggestion_id, status="rejected")


@admin_poetry_bp.route("/admin/poetry/theme-campaign", methods=["GET"])
@require_auth
def admin_poetry_get_campaign():
    err = _require_admin()
    if err:
        return err
    with _get_db().get_conn() as conn:
        return jsonify(_campaign_out(conn))


@admin_poetry_bp.route("/admin/poetry/theme-campaign", methods=["PUT"])
@require_auth
def admin_poetry_put_campaign():
    err = _require_admin()
    if err:
        return err

    body = request.get_json(silent=True) or {}
    if "enabled" in body and not isinstance(body.get("enabled"), bool):
        return jsonify(error="bad_request", message="enabled 需为布尔值"), 400

    title = str(body.get("title") or "").strip()
    subtitle = str(body.get("subtitle") or "").strip()
    ends_at = str(body.get("ends_at") or "").strip()
    if len(title) > 80:
        return jsonify(error="bad_request", message="标题最多 80 字"), 400
    if len(subtitle) > 240:
        return jsonify(error="bad_request", message="说明最多 240 字"), 400
    if ends_at:
        try:
            datetime.fromisoformat(ends_at.replace("Z", "+00:00"))
        except ValueError:
            return jsonify(
                error="bad_request",
                message="ends_at 需为 ISO-8601 时间（留空表示长期开放）",
            ), 400

    with _get_db().get_conn() as conn:
        current = load_campaign(conn)
        saved = save_campaign(
            conn,
            {
                "enabled": body.get("enabled", current.get("enabled", False)),
                "title": title or current.get("title", ""),
                "subtitle": subtitle or current.get("subtitle", ""),
                "ends_at": ends_at,
            },
        )
        out = _campaign_out(conn)
        out["updated_at"] = saved["updated_at"]
    return jsonify(out)
