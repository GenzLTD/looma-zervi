"""
Service record routes blueprint (jobfair-ui-alignment T027).
Ownership: szbenyx

个人服务记录聚合（对标 706）：匹配 / 评分 / 优化 / 预约历史。

Endpoints (blueprint url_prefix="/v1"):
  GET /service-records  - 当前用户服务记录（?type=match|score|improve|appointment 可选过滤，
                          倒序）
                          Returns: {records: [{id, record_type, summary, created_at}], total}
"""
import logging

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.service_record")
service_record_bp = Blueprint("service_record", __name__)

_RECORD_TYPES = ("match", "score", "improve", "appointment")


@service_record_bp.route("/service-records", methods=["GET"])
@require_auth
@require_consent("jobseeker_core")
def list_service_records():
    """个人服务记录（type 过滤、倒序）。"""
    record_type = (request.args.get("type") or "").strip()
    if record_type and record_type not in _RECORD_TYPES:
        return jsonify(error="bad_request",
                       message="type 必须为 match/score/improve/appointment"), 400

    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    db = DatabaseManager(db_path)
    user_id = str(g.user_id)

    try:
        with db.get_conn() as conn:
            if record_type:
                rows = conn.execute(
                    """SELECT id, record_type, summary, created_at FROM service_records
                       WHERE user_id = ? AND record_type = ?
                       ORDER BY created_at DESC LIMIT 100""",
                    (user_id, record_type),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, record_type, summary, created_at FROM service_records
                       WHERE user_id = ?
                       ORDER BY created_at DESC LIMIT 100""",
                    (user_id,),
                ).fetchall()
    except Exception as e:
        logger.error("service records list failed: %s", e)
        return jsonify(error="db_error", message="服务记录读取失败"), 500

    records = [
        {
            "id": str(r["id"]),
            "record_type": str(r["record_type"]),
            "summary": str(r["summary"] or ""),
            "created_at": str(r["created_at"] or ""),
        }
        for r in rows
    ]
    return jsonify(records=records, total=len(records))
