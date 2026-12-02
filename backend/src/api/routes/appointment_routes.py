"""
Appointment routes blueprint (jobfair-ui-alignment T022).
Ownership: szbenyx

参会预约（对标 692）：场次列表 / 报名 / 我的预约。

Endpoints (blueprint url_prefix="/v1/appointments"):
  GET  /sessions  - 场次列表（时段/容量/剩余/截止）；空表自动播种默认场次
                    Returns: {sessions: [{id, venue, date, time_slot, capacity,
                                          booked_count, remaining, deadline,
                                          status, full, closed}]}
  POST /          - 报名（UNIQUE(user_id, session_id) 防重复、容量/截止校验、
                    可识别错误码：bad_request / session_not_found / session_full /
                    session_closed / already_booked）
                    Body: {role, phone, name, id_type, id_number, city,
                           university, education, major, session_id}
                    Returns 201: {appointment: {...}, already_booked: false}
  GET  /mine      - 当前用户已提交预约（倒序）
                    Returns: {appointments: [...]}
"""
import logging
import re
import sqlite3
import uuid

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.appointment")
appointment_bp = Blueprint("appointment", __name__)

_ROLES = ("candidate", "staff")
_PHONE_RE = re.compile(r"^\d{5,20}$")

# 默认场次（百万英才汇南粤 · 2026.12 · 深圳会展中心（福田））
_DEFAULT_SESSIONS = [
    ("s-20261205-am", "深圳会展中心（福田）", "2026-12-05", "上午 09:00-12:00", 500, "2026-12-04 18:00"),
    ("s-20261205-pm", "深圳会展中心（福田）", "2026-12-05", "下午 14:00-17:00", 500, "2026-12-04 18:00"),
    ("s-20261206-am", "深圳会展中心（福田）", "2026-12-06", "上午 09:00-12:00", 500, "2026-12-05 18:00"),
    ("s-20261206-pm", "深圳会展中心（福田）", "2026-12-06", "下午 14:00-17:00", 500, "2026-12-05 18:00"),
]


def _db():
    """Local DatabaseManager（沿 online_resume_routes 模式）。"""
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _seed_default_sessions(conn) -> None:
    """空表时播种默认场次（幂等：仅当表内无任何场次）。"""
    count = conn.execute("SELECT COUNT(*) AS c FROM appointment_sessions").fetchone()["c"]
    if count and count > 0:
        return
    for sid, venue, date, slot, capacity, deadline in _DEFAULT_SESSIONS:
        conn.execute(
            """INSERT OR IGNORE INTO appointment_sessions
                   (id, venue, date, time_slot, capacity, booked_count, deadline, status)
               VALUES (?, ?, ?, ?, ?, 0, ?, 'open')""",
            (sid, venue, date, slot, capacity, deadline),
        )
    logger.info("default appointment sessions seeded: %s", len(_DEFAULT_SESSIONS))


def _session_row_to_dict(row) -> dict:
    remaining = max(0, (row["capacity"] or 0) - (row["booked_count"] or 0))
    return {
        "id": row["id"],
        "venue": row["venue"],
        "date": row["date"],
        "time_slot": row["time_slot"],
        "capacity": row["capacity"],
        "booked_count": row["booked_count"],
        "remaining": remaining,
        "deadline": row["deadline"],
        "status": row["status"],
        "full": remaining <= 0,
        "closed": (row["status"] or "open") != "open",
    }


@appointment_bp.route("/sessions", methods=["GET"])
def list_sessions():
    """场次列表（公开只读；空表自动播种默认场次）。"""
    try:
        db = _db()
        with db.get_conn() as conn:
            _seed_default_sessions(conn)
            rows = conn.execute(
                """SELECT id, venue, date, time_slot, capacity, booked_count, deadline, status
                   FROM appointment_sessions
                   ORDER BY date ASC, time_slot ASC"""
            ).fetchall()
    except Exception as e:
        logger.error("appointment sessions list failed: %s", e)
        return jsonify(error="db_error", message="场次读取失败"), 500

    sessions = [_session_row_to_dict(r) for r in rows]
    return jsonify(sessions=sessions, total=len(sessions))


@appointment_bp.route("/", methods=["POST"], strict_slashes=False)
@require_auth
@require_consent("jobseeker_core")
def book_appointment():
    """提交参会预约：UNIQUE 防重复、容量/截止校验、可识别错误码。"""
    data = request.get_json(silent=True) or {}

    role = str(data.get("role") or "").strip()
    phone = str(data.get("phone") or "").strip()
    name = str(data.get("name") or "").strip()
    id_type = str(data.get("id_type") or "").strip()
    id_number = str(data.get("id_number") or "").strip()
    city = str(data.get("city") or "").strip()
    university = str(data.get("university") or "").strip()
    education = str(data.get("education") or "").strip()
    major = str(data.get("major") or "").strip()
    session_id = str(data.get("session_id") or "").strip()

    if role not in _ROLES:
        return jsonify(error="bad_request", message="参会人员类别不合法"), 400
    for field, label in (("phone", "手机号"), ("name", "姓名"), ("id_type", "证件类型"),
                         ("id_number", "证件号码"), ("session_id", "预约时间")):
        if not str(data.get(field) or "").strip():
            return jsonify(error="bad_request", message=f"请填写{label}"), 400
    if not _PHONE_RE.match(phone):
        return jsonify(error="bad_request", message="请输入正确的手机号"), 400

    user_id = str(g.user_id)
    record_id = str(uuid.uuid4())

    try:
        db = _db()
        with db.get_conn() as conn:
            # 1. 场次存在性 / 状态 / 截止校验
            session = conn.execute(
                "SELECT id, venue, date, time_slot, capacity, booked_count, deadline, status "
                "FROM appointment_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if not session:
                return jsonify(error="session_not_found", message="预约场次不存在"), 404
            if (session["status"] or "open") != "open":
                return jsonify(error="session_closed", message="该场次已截止"), 409

            # 2. 重复预约拦截（UNIQUE(user_id, session_id) 兜底）
            dup = conn.execute(
                "SELECT id FROM appointment_records WHERE user_id = ? AND session_id = ?",
                (user_id, session_id),
            ).fetchone()
            if dup:
                return jsonify(error="already_booked", message="已预约该场次，请勿重复预约"), 409

            # 3. 容量原子扣减（满员回滚）
            cur = conn.execute(
                "UPDATE appointment_sessions SET booked_count = booked_count + 1 "
                "WHERE id = ? AND booked_count < capacity",
                (session_id,),
            )
            if cur.rowcount == 0:
                return jsonify(error="session_full", message="该场次已满员"), 409

            # 4. 落库预约记录 + 服务记录（个人服务记录页数据源）
            try:
                conn.execute(
                    """INSERT INTO appointment_records
                           (id, user_id, role, phone, name, id_type, id_number, city,
                            university, education, major, session_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (record_id, user_id, role, phone, name, id_type, id_number, city,
                     university, education, major, session_id),
                )
            except sqlite3.IntegrityError:
                return jsonify(error="already_booked", message="已预约该场次，请勿重复预约"), 409

            conn.execute(
                """INSERT INTO service_records (id, user_id, record_type, summary, ref_id)
                   VALUES (?, ?, 'appointment', ?, ?)""",
                (str(uuid.uuid4()), user_id,
                 f"{session['date']} {session['time_slot']}", session_id),
            )
    except Exception as e:
        logger.error("appointment book failed: %s", e)
        return jsonify(error="db_error", message="预约提交失败"), 500

    logger.info("appointment booked user=%s session=%s", user_id, session_id)
    return jsonify(
        appointment={
            "id": record_id,
            "user_id": user_id,
            "role": role,
            "phone": phone,
            "name": name,
            "id_type": id_type,
            "id_number": id_number,
            "city": city,
            "university": university,
            "education": education,
            "major": major,
            "session_id": session_id,
            "session_date": session["date"],
            "session_time_slot": session["time_slot"],
            "session_venue": session["venue"],
        },
        already_booked=False,
    ), 201


@appointment_bp.route("/mine", methods=["GET"])
@require_auth
@require_consent("jobseeker_core")
def my_appointments():
    """当前用户已提交预约（倒序）。"""
    user_id = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            rows = conn.execute(
                """SELECT a.id, a.role, a.phone, a.name, a.id_type, a.id_number,
                          a.city, a.university, a.education, a.major, a.session_id,
                          a.submitted_at, s.date AS session_date,
                          s.time_slot AS session_time_slot, s.venue AS session_venue
                   FROM appointment_records a
                   LEFT JOIN appointment_sessions s ON s.id = a.session_id
                   WHERE a.user_id = ?
                   ORDER BY a.submitted_at DESC
                   LIMIT 50""",
                (user_id,),
            ).fetchall()
    except Exception as e:
        logger.error("appointment mine failed: %s", e)
        return jsonify(error="db_error", message="预约记录读取失败"), 500

    appointments = [dict(r) for r in rows]
    return jsonify(appointments=appointments, total=len(appointments))
