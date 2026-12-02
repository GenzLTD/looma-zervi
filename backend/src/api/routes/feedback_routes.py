"""
Feedback routes blueprint (jobfair-ui-alignment T027).
Ownership: szbenyx

意见反馈（对标 706）：文本输入（长度校验）+ 提交。

Endpoints (blueprint url_prefix="/v1"):
  POST /feedback  - 提交反馈  Body: {content: str}
                    Returns: {success: true, feedback_id}
"""
import logging
import uuid

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.feedback")
feedback_bp = Blueprint("feedback", __name__)

_MAX_CONTENT_CHARS = 1000


@feedback_bp.route("/feedback", methods=["POST"])
@require_auth
@require_consent("jobseeker_core")
def submit_feedback():
    """提交意见反馈（内容非空、长度 ≤1000 字）。"""
    data = request.get_json(silent=True) or {}
    content = str(data.get("content") or "").strip()

    if not content:
        return jsonify(error="bad_request", message="请输入反馈内容"), 400
    if len(content) > _MAX_CONTENT_CHARS:
        return jsonify(error="payload_too_large",
                       message="反馈内容过长，请精简后提交"), 413

    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    db = DatabaseManager(db_path)
    feedback_id = str(uuid.uuid4())
    user_id = str(g.user_id)

    try:
        with db.get_conn() as conn:
            conn.execute(
                "INSERT INTO feedback (id, user_id, content) VALUES (?, ?, ?)",
                (feedback_id, user_id, content),
            )
    except Exception as e:
        logger.error("feedback submit failed: %s", e)
        return jsonify(error="db_error", message="反馈提交失败"), 500

    logger.info("feedback submitted user=%s chars=%s", user_id, len(content))
    return jsonify(success=True, feedback_id=feedback_id)
