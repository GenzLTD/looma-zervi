"""
招聘会按场次授权。角色写在 jobfair_event_members，不写 users.role。

Endpoints (url_prefix=/v1/jobfair):
  GET  /events                         管理员看全部；其他人只看自己参加的场次
  POST /events                         开办一场；调用者成为 organizer
  GET  /events/<event_id>              本场成员或管理员读取场次和已登记企业
  POST /events/<event_id>/close        主办方或管理员关闭本场
  POST /events/<event_id>/open         主办方或管理员重新开放本场
  POST /events/<event_id>/members      organizer 授予 exhibitor / jobseeker / organizer
  POST /events/<event_id>/sessions/<session_id>
                                       把已有预约场次挂到这场
  POST /events/<event_id>/companies    organizer 把参会企业登记到本场
  GET  /events/<event_id>/appointments organizer 读取报名，含证件号
  POST /events/<event_id>/fit          会前适配评估（决策层）：
                                       简历/技能画像 vs 本场已登记企业 + 已发布 JD，
                                       回答「值不值得去」，与预约无关
  POST /check-in                       登录用户签到。写 jobfair_checkins，不授予成员
  POST /check-in/visitor               访客轻量签到（无鉴权，NTAG 短 ID 标识）
  POST /passport/bind                  登录用户用短 ID 认领访客签到并建立绑定会话
  POST /passport/revoke                登录用户撤销自己在某场的 active 绑定会话
  GET  /passport/view                  设备显示视图（无鉴权只读），产出 result_show 五字段

授权桥第一层（静态 short_id 只作关联句柄，服务端持有会话状态）：
  一次性绑定 —— 同一 (short_id, event_id) 只允许一个 active 会话（部分唯一索引）；
  旧会话失效 —— 换人重绑时旧 active 置 superseded，同人重绑幂等；
  撤销 —— revoke 端点或活动关闭时 active 置 revoked。
  JWT 无状态，会话有效性只认这里的 bind_status，不认 token 自带声明。
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.jobfair_event")
jobfair_event_bp = Blueprint("jobfair_event", __name__)

MEMBER_ROLES = ("organizer", "exhibitor", "jobseeker")

# ── 会前适配评估的本地打分（不走 LLM，保持轻量可反复调用） ──
# 词元化：拉丁/数字技术词（React、K8s、Python3）原样；中文按相邻二元组（前端/算法类词可命中）。
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z0-9+#._/-]{2,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_MAX_RESUME_TEXT = 8000
# ai-passport NTAG 短 ID：合同为 4-hex（如 a1b2/defc），放宽到 4-32 位字母数字
# 以兼容未来扩展；不含连字符/空格，避免把 URL 或 token 塞进标识字段。
_SHORT_ID_RE = re.compile(r"[A-Za-z0-9]{4,32}")
_TOP_JOBS_LIMIT = 3
_MATCHED_KEYWORDS_LIMIT = 20


def _fit_tokens(text: str) -> set[str]:
    """把文本词元化：拉丁词 + 中文二元组（小写归一）。"""
    tokens: set[str] = set()
    for m in _LATIN_TOKEN_RE.finditer(text or ""):
        tokens.add(m.group(0).lower())
    for seg in _CJK_RE.findall(text or ""):
        for i in range(len(seg) - 1):
            tokens.add(seg[i : i + 2])
    return tokens


def _overlap_pct(resume_tokens: set[str], jd_tokens: set[str]) -> tuple[int, list[str]]:
    """简历词元对 JD 词元的覆盖率（0-100）+ 命中词元列表。"""
    if not jd_tokens:
        return 0, []
    common = resume_tokens & jd_tokens
    pct = min(100, int(len(common) * 100 / len(jd_tokens)))
    return pct, sorted(common)


def _db():
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _can_open_event() -> bool:
    if g.get("user_role") == "admin":
        return True
    flask_env = (current_app.config.get("FLASK_ENV") or "").lower()
    return flask_env in ("development", "testing")


def _member_role(conn, event_id: str, user_id: str) -> str | None:
    row = conn.execute(
        """SELECT role FROM jobfair_event_members
           WHERE event_id = ? AND user_id = ?""",
        (event_id, user_id),
    ).fetchone()
    return row["role"] if row else None


def _is_admin() -> bool:
    return g.get("user_role") == "admin"


def _can_manage(conn, event_id: str) -> bool:
    if _is_admin():
        return True
    return _member_role(conn, event_id, str(g.user_id)) == "organizer"


def _event_payload(row, role: str | None, company_count: int) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "status": row["status"],
        "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "role": role,
        "company_count": company_count,
    }


@jobfair_event_bp.route("/events", methods=["GET"])
@require_auth
def list_events():
    """管理员列出全部场次。其他人只看到自己有角色的场次。不含报名证件号。"""
    user_id = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            from src.api.seeking import _ensure_event_window

            _ensure_event_window(conn)
            if _is_admin():
                rows = conn.execute(
                    """SELECT e.id, e.name, e.status, e.starts_at, e.ends_at,
                              m.role AS role,
                              (SELECT COUNT(*) FROM jobfair_event_companies c
                               WHERE c.event_id = e.id) AS company_count
                       FROM jobfair_events e
                       LEFT JOIN jobfair_event_members m
                         ON m.event_id = e.id AND m.user_id = ?
                       ORDER BY e.created_at DESC""",
                    (user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT e.id, e.name, e.status, e.starts_at, e.ends_at,
                              m.role AS role,
                              (SELECT COUNT(*) FROM jobfair_event_companies c
                               WHERE c.event_id = e.id) AS company_count
                       FROM jobfair_events e
                       JOIN jobfair_event_members m ON m.event_id = e.id
                       WHERE m.user_id = ?
                       ORDER BY e.created_at DESC""",
                    (user_id,),
                ).fetchall()
    except Exception as e:
        logger.error("jobfair list events failed: %s", e)
        return jsonify(error="db_error", message="招聘会列表读取失败"), 500

    events = [
        _event_payload(row, row["role"], int(row["company_count"] or 0))
        for row in rows
    ]
    return jsonify(events=events, total=len(events))


@jobfair_event_bp.route("/events", methods=["POST"])
@require_auth
def create_event():
    """开办一场招聘会。生产环境只允许 admin；调用者成为该场 organizer。"""
    if not _can_open_event():
        return jsonify(error="forbidden", message="只有管理员可以开办招聘会"), 403

    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name:
        return jsonify(error="bad_request", message="请填写招聘会名称"), 400
    starts_at = str(data.get("starts_at") or "").strip() or None
    ends_at = str(data.get("ends_at") or "").strip() or None

    event_id = str(uuid.uuid4())
    member_id = str(uuid.uuid4())
    user_id = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            from src.api.seeking import _ensure_event_window

            _ensure_event_window(conn)
            conn.execute(
                """INSERT INTO jobfair_events (id, name, status, starts_at, ends_at)
                   VALUES (?, ?, 'open', ?, ?)""",
                (event_id, name, starts_at, ends_at),
            )
            conn.execute(
                """INSERT INTO jobfair_event_members (id, event_id, user_id, role)
                   VALUES (?, ?, ?, 'organizer')""",
                (member_id, event_id, user_id),
            )
    except Exception as e:
        logger.error("jobfair create event failed: %s", e)
        return jsonify(error="db_error", message="开办招聘会失败"), 500

    return jsonify(event={
        "id": event_id,
        "name": name,
        "status": "open",
        "role": "organizer",
        "starts_at": starts_at,
        "ends_at": ends_at,
    }), 201


def _load_managed_event(event_id: str):
    db = _db()
    with db.get_conn() as conn:
        from src.api.seeking import _ensure_event_window

        _ensure_event_window(conn)
        row = conn.execute(
            """SELECT id, name, status, starts_at, ends_at
               FROM jobfair_events WHERE id = ?""",
            (event_id,),
        ).fetchone()
        if not row:
            return None, None, None
        role = _member_role(conn, event_id, str(g.user_id))
        companies = _load_event_companies(conn, event_id)
        return dict(row), role, companies


@jobfair_event_bp.route("/events/<event_id>", methods=["GET"])
@require_auth
def get_event(event_id: str):
    """本场成员或管理员读取场次。只返回企业名单，不返回报名证件号。"""
    try:
        event, role, companies = _load_managed_event(event_id)
    except Exception as e:
        logger.error("jobfair get event failed: %s", e)
        return jsonify(error="db_error", message="招聘会读取失败"), 500
    if not event:
        return jsonify(error="not_found", message="招聘会不存在"), 404
    if not role and not _is_admin():
        return jsonify(error="forbidden", message="你不是本场成员"), 403
    payload = _event_payload(event, role, len(companies or []))
    payload["companies"] = [
        {"id": item["id"], "name": item["name"]}
        for item in (companies or [])
    ]
    return jsonify(event=payload)


def _set_event_status(event_id: str, status: str):
    try:
        db = _db()
        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT id FROM jobfair_events WHERE id = ?", (event_id,)
            ).fetchone()
            if not row:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            if not _can_manage(conn, event_id):
                return jsonify(error="forbidden", message="只有本场主办方可以改这场的开放状态"), 403
            conn.execute(
                "UPDATE jobfair_events SET status = ? WHERE id = ?",
                (status, event_id),
            )
            # 规则3：活动结束，本场所有绑定会话统一失效（授权桥不再放行）。
            # 只在 close 时撤销；重新 open 不复活旧会话，需重新刷卡绑定。
            if status == "closed":
                conn.execute(
                    """UPDATE jobfair_checkins
                          SET bind_status = 'revoked', revoked_at = ?
                        WHERE event_id = ? AND bind_status = 'active'""",
                    (_utcnow(), event_id),
                )
    except Exception as e:
        logger.error("jobfair status change failed: %s", e)
        return jsonify(error="db_error", message="招聘会状态更新失败"), 500
    return jsonify(event_id=event_id, status=status)


@jobfair_event_bp.route("/events/<event_id>/close", methods=["POST"])
@require_auth
def close_event(event_id: str):
    """关闭后，求职窗口不再列出本场，匹配也会拒绝。"""
    return _set_event_status(event_id, "closed")


@jobfair_event_bp.route("/events/<event_id>/open", methods=["POST"])
@require_auth
def open_event(event_id: str):
    return _set_event_status(event_id, "open")


@jobfair_event_bp.route("/events/<event_id>/members", methods=["POST"])
@require_auth
def grant_member(event_id: str):
    """主办方授予本场角色。不修改 users.role。"""
    data = request.get_json(silent=True) or {}
    target_id = str(data.get("user_id") or "").strip()
    role = str(data.get("role") or "").strip()
    if not target_id or role not in MEMBER_ROLES:
        return jsonify(error="bad_request", message="需要 user_id，以及 organizer、exhibitor 或 jobseeker"), 400

    actor = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            event = conn.execute(
                "SELECT id FROM jobfair_events WHERE id = ?", (event_id,)
            ).fetchone()
            if not event:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            actor_role = _member_role(conn, event_id, actor)
            if actor_role != "organizer" and g.get("user_role") != "admin":
                return jsonify(error="forbidden", message="只有本场主办方可以授予角色"), 403
            conn.execute(
                """INSERT INTO jobfair_event_members (id, event_id, user_id, role)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(event_id, user_id) DO UPDATE SET role = excluded.role""",
                (str(uuid.uuid4()), event_id, target_id, role),
            )
    except Exception as e:
        logger.error("jobfair grant member failed: %s", e)
        return jsonify(error="db_error", message="授予角色失败"), 500

    return jsonify(event_id=event_id, user_id=target_id, role=role)


@jobfair_event_bp.route("/events/<event_id>/sessions/<session_id>", methods=["POST"])
@require_auth
def attach_session(event_id: str, session_id: str):
    """把预约场次挂到这场。未挂靠的场次不会出现在主办方名册里。"""
    actor = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            actor_role = _member_role(conn, event_id, actor)
            if actor_role != "organizer" and g.get("user_role") != "admin":
                return jsonify(error="forbidden", message="只有本场主办方可以挂靠场次"), 403
            cur = conn.execute(
                "UPDATE appointment_sessions SET event_id = ? WHERE id = ?",
                (event_id, session_id),
            )
            if cur.rowcount == 0:
                return jsonify(error="not_found", message="预约场次不存在"), 404
    except Exception as e:
        logger.error("jobfair attach session failed: %s", e)
        return jsonify(error="db_error", message="挂靠场次失败"), 500
    return jsonify(event_id=event_id, session_id=session_id)


@jobfair_event_bp.route("/events/<event_id>/appointments", methods=["GET"])
@require_auth
def list_event_appointments(event_id: str):
    """证件号只返回给本场 organizer。求职者读自己的预约仍走 /v1/appointments/mine。"""
    actor = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            actor_role = _member_role(conn, event_id, actor)
            if actor_role != "organizer" and g.get("user_role") != "admin":
                return jsonify(error="forbidden", message="只有本场主办方可以查看报名证件号"), 403
            rows = conn.execute(
                """SELECT a.id, a.user_id, a.role, a.phone, a.name, a.id_type, a.id_number,
                          a.city, a.session_id, a.submitted_at
                   FROM appointment_records a
                   JOIN appointment_sessions s ON s.id = a.session_id
                   WHERE s.event_id = ?
                   ORDER BY a.submitted_at DESC
                   LIMIT 200""",
                (event_id,),
            ).fetchall()
    except Exception as e:
        logger.error("jobfair roster failed: %s", e)
        return jsonify(error="db_error", message="报名名册读取失败"), 500

    return jsonify(appointments=[dict(r) for r in rows], total=len(rows))


@jobfair_event_bp.route("/events/<event_id>/companies", methods=["POST"])
@require_auth
def attach_companies(event_id: str):
    """主办方把参会企业登记到本场（幂等）。

    Body: { "company_id": "..." } 或 { "company_ids": ["...", ...] }。
    企业须已存在于 companies 表；登记关系写 jobfair_event_companies，
    不改 companies 主表。fit 评估以此圈定本场企业/岗位范围。
    """
    data = request.get_json(silent=True) or {}
    company_ids: list[str] = []
    raw_single = str(data.get("company_id") or "").strip()
    if raw_single:
        company_ids.append(raw_single)
    raw_list = data.get("company_ids")
    if isinstance(raw_list, list):
        for cid in raw_list:
            cid = str(cid or "").strip()
            if cid and cid not in company_ids:
                company_ids.append(cid)
    if not company_ids:
        return jsonify(error="bad_request", message="需要 company_id 或 company_ids"), 400

    actor = str(g.user_id)
    try:
        db = _db()
        with db.get_conn() as conn:
            actor_role = _member_role(conn, event_id, actor)
            if actor_role != "organizer" and g.get("user_role") != "admin":
                return jsonify(error="forbidden", message="只有本场主办方可以登记参会企业"), 403

            placeholders = ",".join("?" for _ in company_ids)
            found = {
                r["id"]
                for r in conn.execute(
                    f"SELECT id FROM companies WHERE id IN ({placeholders})",
                    tuple(company_ids),
                ).fetchall()
            }
            missing = [cid for cid in company_ids if cid not in found]
            if missing:
                return jsonify(
                    error="not_found",
                    message=f"企业不存在：{', '.join(missing[:5])}",
                ), 404

            attached = 0
            for cid in company_ids:
                cur = conn.execute(
                    """INSERT OR IGNORE INTO jobfair_event_companies (id, event_id, company_id)
                       VALUES (?, ?, ?)""",
                    (str(uuid.uuid4()), event_id, cid),
                )
                attached += cur.rowcount
    except Exception as e:
        logger.error("jobfair attach companies failed: %s", e)
        return jsonify(error="db_error", message="登记参会企业失败"), 500

    total = len(company_ids)
    logger.info("jobfair companies attached event=%s requested=%s new=%s", event_id, total, attached)
    return jsonify(event_id=event_id, requested=total, attached=attached)


def _load_event_companies(conn, event_id: str) -> list[dict]:
    """本场已登记企业（含行业），按登记顺序。"""
    rows = conn.execute(
        """SELECT c.id, c.name, c.booth_no, c.industry, c.city, c.attendance
           FROM jobfair_event_companies ec
           JOIN companies c ON c.id = ec.company_id
           WHERE ec.event_id = ?
           ORDER BY ec.created_at""",
        (event_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _load_event_jobs(event_companies: list[dict]) -> list[dict]:
    """本场已发布岗位：持久化岗位中企业名命中本场登记企业（现拿现算）。"""
    names = {c["name"] for c in event_companies}
    if not names:
        return []
    try:
        from src.api.routes.jobs_routes import _get_persisted_jobs

        return [j for j in _get_persisted_jobs() if (j.get("company") or "") in names]
    except Exception as e:
        logger.warning("jobfair fit: load event jobs skipped: %s", e)
        return []


def _resolve_fit_resume(data: dict, user_id: str) -> tuple[str, str]:
    """解析评估用简历文本：显式文本 > 指定附件 > 在线简历 > 最新附件。

    返回 (text, source)；source: provided | attachment | online；无简历返回 ("", "")。
    """
    explicit = str(data.get("resume_text") or "").strip()[:_MAX_RESUME_TEXT]
    if explicit:
        return explicit, "provided"

    from src.api.routes.online_resume_routes import (
        _load_attachment_resume_text,
        _load_online_resume_text,
    )

    resume_id = str(data.get("resume_id") or "").strip()
    if resume_id:
        text, _title = _load_attachment_resume_text(user_id, resume_id)
        if text.strip():
            return text[:_MAX_RESUME_TEXT], "attachment"

    text = _load_online_resume_text(user_id)
    if text.strip():
        return text[:_MAX_RESUME_TEXT], "online"

    text, _title = _load_attachment_resume_text(user_id, "")
    if text.strip():
        return text[:_MAX_RESUME_TEXT], "attachment"
    return "", ""


@jobfair_event_bp.route("/check-in", methods=["POST"])
@require_auth
@require_consent("jobseeker_core")
def check_in():
    """现场签到。已登录且已授 jobseeker_core。只记账，不写入本场成员。

    Body: { "event_id": "...", "intent": "..." }。event_id 必填；intent 可选。
    不读简历，不返回 token，不把签到人写成 jobseeker。
    """
    data = request.get_json(silent=True) or {}
    user_id = str(g.user_id)
    event_id = str(data.get("event_id") or "").strip()
    intent = str(data.get("intent") or "").strip()
    if not event_id:
        return jsonify(error="bad_request", message="请指定招聘会"), 400

    checkin_id = str(uuid.uuid4())
    try:
        db = _db()
        with db.get_conn() as conn:
            event = conn.execute(
                "SELECT id, status FROM jobfair_events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if not event:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            if dict(event)["status"] == "closed":
                return jsonify(error="forbidden", message="招聘会已结束"), 403
            conn.execute(
                """INSERT INTO jobfair_checkins
                       (id, user_id, identity_type, event_id, intent)
                   VALUES (?, ?, 'jobseeker', ?, ?)""",
                (checkin_id, user_id, event_id, intent),
            )
    except Exception as e:
        logger.error("jobfair check-in failed: %s", e)
        return jsonify(error="db_error", message="签到失败"), 500

    logger.info("jobfair check-in event=%s user=%s checkin=%s", event_id, user_id, checkin_id)
    return jsonify(
        checked_in=True,
        checkin_id=checkin_id,
        identity_type="jobseeker",
        user_id=user_id,
        event_id=event_id,
        intent=intent,
    )


@jobfair_event_bp.route("/check-in/visitor", methods=["POST"])
def check_in_visitor():
    """访客轻量签到（无鉴权）。

    面向未预约、无账号的到场者（典型是求职者亲属）。身份载体是 ai-passport
    NTAG 短 ID（short_id），不另造临时码。只记账，不写入本场成员、不读简历、
    不返回 token。user_id 为 NULL，identity_type=visitor。

    Body: { "event_id": "...", "short_id": "...", "intent": "...",
            "visitor_relation": "亲属" }。
    event_id、short_id 必填；intent、visitor_relation 可选。
    """
    data = request.get_json(silent=True) or {}
    event_id = str(data.get("event_id") or "").strip()
    short_id = str(data.get("short_id") or "").strip()
    intent = str(data.get("intent") or "").strip()
    relation = str(data.get("visitor_relation") or "").strip()
    if not event_id or not short_id:
        return jsonify(error="bad_request", message="请指定招聘会和访客短 ID"), 400
    if not _SHORT_ID_RE.fullmatch(short_id):
        return jsonify(error="bad_request", message="短 ID 格式不合法"), 400

    checkin_id = str(uuid.uuid4())
    try:
        db = _db()
        with db.get_conn() as conn:
            event = conn.execute(
                "SELECT id, status FROM jobfair_events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if not event:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            if dict(event)["status"] == "closed":
                return jsonify(error="forbidden", message="招聘会已结束"), 403
            conn.execute(
                """INSERT INTO jobfair_checkins
                       (id, user_id, identity_type, short_id, visitor_relation, event_id, intent)
                   VALUES (?, NULL, 'visitor', ?, ?, ?, ?)""",
                (checkin_id, short_id, relation, event_id, intent),
            )
    except Exception as e:
        logger.error("jobfair visitor check-in failed: %s", e)
        return jsonify(error="db_error", message="签到失败"), 500

    logger.info(
        "jobfair visitor check-in event=%s short_id=%s checkin=%s",
        event_id, short_id, checkin_id,
    )
    return jsonify(
        checked_in=True,
        checkin_id=checkin_id,
        identity_type="visitor",
        user_id=None,
        short_id=short_id,
        visitor_relation=relation,
        event_id=event_id,
        intent=intent,
    )


def _utcnow() -> str:
    """统一时间格式（ISO-8601 UTC），SQLite 文本列与 PG timestamptz 都能存。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _active_session(conn, short_id: str, event_id: str):
    """当前仍有效的绑定会话行；不存在返回 None。"""
    return conn.execute(
        """SELECT id, user_id, bind_session_id, bind_status, bound_at
             FROM jobfair_checkins
            WHERE short_id = ? AND event_id = ? AND bind_status = 'active'
            LIMIT 1""",
        (short_id, event_id),
    ).fetchone()


@jobfair_event_bp.route("/passport/bind", methods=["POST"])
@require_auth
def bind_short_id():
    """用短 ID 认领访客签到并建立绑定会话（授权桥第一层）。

    三条规则：
      1. 一次性绑定：同一 (short_id, event_id) 只允许一个 active 会话，由
         uq_jobfair_checkins_active_bind 部分唯一索引兜底；
      2. 旧会话失效：换人重绑时先把旧 active 置 superseded，再建新会话；
         同一用户重复绑定幂等，直接返回现有会话，不新发、不失效；
      3. 撤销：见 /passport/revoke 与活动 close。

    只回填 user_id 并写会话状态，不授予成员、不读简历、不返回 token。
    Body: { "short_id": "...", "event_id": "..." }，两者必填。
    """
    data = request.get_json(silent=True) or {}
    short_id = str(data.get("short_id") or "").strip()
    event_id = str(data.get("event_id") or "").strip()
    if not event_id or not short_id:
        return jsonify(error="bad_request", message="请指定招聘会和短 ID"), 400
    if not _SHORT_ID_RE.fullmatch(short_id):
        return jsonify(error="bad_request", message="短 ID 格式不合法"), 400
    user_id = str(g.user_id)

    try:
        db = _db()
        with db.get_conn() as conn:
            event = conn.execute(
                "SELECT id, status FROM jobfair_events WHERE id = ?", (event_id,)
            ).fetchone()
            if not event:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            if dict(event)["status"] == "closed":
                return jsonify(error="forbidden", message="招聘会已结束"), 403

            rows = conn.execute(
                """SELECT id, user_id, bind_status, bind_session_id FROM jobfair_checkins
                    WHERE short_id = ? AND event_id = ? AND identity_type = 'visitor'""",
                (short_id, event_id),
            ).fetchall()
            if not rows:
                return jsonify(
                    error="not_found",
                    message="未找到可认领的访客签到（短 ID 不存在或场次不符）",
                ), 404

            active = next((r for r in rows if r["bind_status"] == "active"), None)
            # 规则2 前半：同人重绑幂等，不新发会话、不让自己的旧 token 失效。
            if active and (active["user_id"] or "") == user_id:
                return jsonify(
                    bound=True,
                    idempotent=True,
                    short_id=short_id,
                    event_id=event_id,
                    user_id=user_id,
                    session_id=active["bind_session_id"],
                    bind_status="active",
                )

            now = _utcnow()
            session_id = str(uuid.uuid4())
            # 规则2 后半：换人重绑——先整体失效旧 active，再认领到新用户。
            # 部分唯一索引保证并发下也只有一个 active；同事务提交，无中间态。
            if active:
                conn.execute(
                    """UPDATE jobfair_checkins
                          SET bind_status = 'superseded', revoked_at = ?
                        WHERE short_id = ? AND event_id = ? AND bind_status = 'active'""",
                    (now, short_id, event_id),
                )
            # 认领所有未绑定的 visitor 行（保留轨迹）。新会话载体必须落在
            # 尚未认领的行上：换人重绑时旧 active 行的 user_id 得保留作历史。
            # 若每行都已认领（换人场景只有一条签到行），新插一条签到行承载新
            # 会话，绝不覆盖旧行 user_id——宣告"卡换人"而非抹掉上一位轨迹。
            unclaimed = [r for r in rows if not (r["user_id"] or "")]
            if unclaimed:
                carrier_id = min(unclaimed, key=lambda r: r["id"])["id"]
                conn.execute(
                    """UPDATE jobfair_checkins
                          SET user_id = ?
                        WHERE short_id = ? AND event_id = ? AND identity_type = 'visitor'
                          AND (user_id IS NULL OR user_id = '')""",
                    (user_id, short_id, event_id),
                )
            else:
                carrier_id = str(uuid.uuid4())
                conn.execute(
                    """INSERT INTO jobfair_checkins
                           (id, user_id, identity_type, short_id, event_id, checked_in_at)
                       VALUES (?, ?, 'visitor', ?, ?, ?)""",
                    (carrier_id, user_id, short_id, event_id, now),
                )
            conn.execute(
                """UPDATE jobfair_checkins
                      SET user_id = ?, bind_session_id = ?, bind_status = 'active',
                          bound_at = ?, revoked_at = NULL
                    WHERE id = ?""",
                (user_id, session_id, now, carrier_id),
            )
    except Exception as e:
        logger.error("jobfair passport bind failed: %s", e)
        return jsonify(error="db_error", message="绑定失败"), 500

    logger.info(
        "jobfair passport bind event=%s short_id=%s user=%s session=%s superseded=%s",
        event_id, short_id, user_id, session_id, bool(active),
    )
    return jsonify(
        bound=True,
        idempotent=False,
        short_id=short_id,
        event_id=event_id,
        user_id=user_id,
        session_id=session_id,
        bind_status="active",
        superseded=bool(active),
    )


@jobfair_event_bp.route("/passport/revoke", methods=["POST"])
@require_auth
def revoke_short_id():
    """撤销本人在某场的 active 绑定会话（规则3）。

    只撤销调用者自己的会话；传 short_id 则精确撤销该短 ID，否则撤销本人在
    该场全部 active 会话。幂等：无 active 也返回 revoked=True、revoked=0。
    Body: { "event_id": "...", "short_id": "..."? }，event_id 必填。
    """
    data = request.get_json(silent=True) or {}
    event_id = str(data.get("event_id") or "").strip()
    short_id = str(data.get("short_id") or "").strip()
    if not event_id:
        return jsonify(error="bad_request", message="请指定招聘会"), 400
    user_id = str(g.user_id)

    try:
        db = _db()
        with db.get_conn() as conn:
            sql = (
                """UPDATE jobfair_checkins
                      SET bind_status = 'revoked', revoked_at = ?
                    WHERE event_id = ? AND user_id = ? AND bind_status = 'active'"""
            )
            params = [_utcnow(), event_id, user_id]
            if short_id:
                sql += " AND short_id = ?"
                params.append(short_id)
            cur = conn.execute(sql, params)
            revoked = cur.rowcount
    except Exception as e:
        logger.error("jobfair passport revoke failed: %s", e)
        return jsonify(error="db_error", message="撤销失败"), 500

    logger.info("jobfair passport revoke event=%s user=%s short_id=%s revoked=%s",
                event_id, user_id, short_id or "*", revoked)
    return jsonify(
        revoked=True,
        event_id=event_id,
        short_id=short_id or None,
        revoked_count=revoked,
    )


# ── ai-passport result_show 显示契约（106 母舰接入提案 §5.2）──
# 牌机只消费视图：kind/headline/lines/status/ttl_s 五个字段，越界即截断。
_PASSPORT_VIEW_KIND = "jobfair.checkin"
_HEADLINE_LIMIT = 24
_LINE_LIMIT = 20
_MAX_LINES = 3
_STATUS_LIMIT = 16
_VIEW_TTL_S = 120
_EMPTY_TTL_S = 30


def _clip(text: str, limit: int) -> str:
    """按字符数截断，保证设备显示宽度（中文按 1 字符计）。"""
    s = str(text or "").strip()
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _hhmm(value: str) -> str:
    """兼容 SQLite datetime('now') 与 ISO-8601，取 HH:MM。"""
    s = str(value or "").strip()
    if len(s) >= 16 and s[4:5] == "-" and s[13:14] == ":":
        return s[11:16]
    return ""


@jobfair_event_bp.route("/passport/view", methods=["GET"])
def passport_view():
    """设备显示视图：把签到/绑定状态压成 result_show 五字段（无鉴权只读）。

    GET /v1/jobfair/passport/view?short_id=<id>[&event_id=<id>]
    面向 M5 网关 / 鸿蒙调试页，产出可直接转发给牌机 result_show：
      kind=jobfair.checkin、headline<=24、lines<=3x20、status<=16、ttl_s 30-600。
    严格只读、不建行；不回 short_id/user_id/event_id/checkin_id 等标识；
    query 里 token/resume/profile 之类参数一律忽略。无签到或场次失效时
    返回显式 empty/degraded，不编造业务数据。速率限制与网关凭据保护
    留到设备凭据裁定（Phase 4）之后。
    """
    short_id = str(request.args.get("short_id") or "").strip()
    event_id = str(request.args.get("event_id") or "").strip()
    if not short_id or not _SHORT_ID_RE.fullmatch(short_id):
        return jsonify(error="bad_request", message="短 ID 格式不合法"), 400

    try:
        db = _db()
        with db.get_conn() as conn:
            sql = """SELECT id, event_id, checked_in_at, bind_status
                       FROM jobfair_checkins
                      WHERE short_id = ?"""
            params = [short_id]
            if event_id:
                sql += " AND event_id = ?"
                params.append(event_id)
            sql += " ORDER BY checked_in_at DESC, id DESC LIMIT 1"
            row = conn.execute(sql, params).fetchone()
            if not row:
                return jsonify(
                    kind=_PASSPORT_VIEW_KIND,
                    headline="未找到入场记录",
                    lines=[],
                    status="empty",
                    ttl_s=_EMPTY_TTL_S,
                )
            rec = dict(row)
            ev = conn.execute(
                "SELECT id, name, status FROM jobfair_events WHERE id = ?",
                (rec["event_id"],),
            ).fetchone()
            companies = conn.execute(
                "SELECT COUNT(*) AS n FROM jobfair_event_companies WHERE event_id = ?",
                (rec["event_id"],),
            ).fetchone()
    except Exception as e:
        logger.error("jobfair passport view failed: %s", e)
        return jsonify(error="db_error", message="读取入场视图失败"), 500

    company_n = int((dict(companies)["n"] if companies else 0) or 0)
    event = dict(ev) if ev else None
    hhmm = _hhmm(rec["checked_in_at"])
    lines = [_clip(f"{hhmm} 入场" if hhmm else "已入场", _LINE_LIMIT)]
    if company_n > 0:
        lines.append(_clip(f"本场 {company_n} 家企业", _LINE_LIMIT))

    bind_status = rec["bind_status"]
    if bind_status == "active":
        lines.append(_clip("已绑定会话", _LINE_LIMIT))
        status = "已入场·已绑定"
    elif bind_status in ("superseded", "revoked"):
        lines.append(_clip("会话已失效", _LINE_LIMIT))
        status = "degraded"
    else:
        status = "已入场·未绑定"
    if event and event["status"] == "closed":
        lines.append(_clip("本场已结束", _LINE_LIMIT))
        status = "degraded"

    return jsonify(
        kind=_PASSPORT_VIEW_KIND,
        headline=_clip(
            f"{event['name']} · 入场" if event else "入场签到", _HEADLINE_LIMIT
        ),
        lines=lines[:_MAX_LINES],
        status=_clip(status, _STATUS_LIMIT),
        ttl_s=_VIEW_TTL_S,
    )


@jobfair_event_bp.route("/events/<event_id>/booths", methods=["GET"])
def event_booths(event_id: str):
    """场次展位表：公开匿名只读（无鉴权、无 PII、无外呼）。

    GET /v1/jobfair/events/<event_id>/booths
    面向 M5 网关（三层契约 §2.2）：106 只提供「事实清单」——展位号 +
    企业全称 + 已回填简称；选 2-3 行、压 20 字、参与度日志由 M5 完成，
    106 不替 M5 排版。只返回已登记到本场且展位号非空的企业；short_name
    未回填时回落空串（M5 自行降级措辞），绝不拿全称截断凑数。场次不存在
    返回 404；已关闭场次仍返回数据（event_status 供端上降级）。

    注意：split 模式（THOMAS_SCHEMA_SPLIT=1，默认）下 schema_loader 只做
    CREATE IF NOT EXISTS，已存在的 companies 表不会自动补 short_name 列；
    本端点按 PRAGMA 探测自适应——列缺失时回落基础查询（short_name 一律
    空串），绝不 500。正式补列由 scripts/backfill_company_short_names.py
    幂等完成（部署后跑一次即可）。
    """
    try:
        db = _db()
        with db.get_conn() as conn:
            ev = conn.execute(
                "SELECT id, name, status FROM jobfair_events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if not ev:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            cols = {r[1] for r in conn.execute("PRAGMA table_info(companies)")}
            has_short = "short_name" in cols
            sql = """SELECT co.booth_no, co.name{}
                     FROM jobfair_event_companies ec
                     JOIN companies co ON co.id = ec.company_id
                    WHERE ec.event_id = ? AND co.booth_no <> ''
                    ORDER BY co.booth_no, co_name""".format(
                ", co.short_name" if has_short else ", '' AS short_name"
            ).replace("co_name", "co.name")
            rows = conn.execute(sql, (event_id,)).fetchall()
    except Exception as e:
        logger.error("jobfair booths failed: %s", e)
        return jsonify(error="db_error", message="读取展位表失败"), 500

    event = dict(ev)
    booths = [
        {
            "booth_no": r["booth_no"],
            "name": r["name"],
            "short_name": (r["short_name"] or "").strip(),
        }
        for r in rows
    ]
    return jsonify(
        event_id=event["id"],
        event_name=event["name"],
        event_status=event["status"],
        count=len(booths),
        booths=booths,
    )


@jobfair_event_bp.route("/events/<event_id>/fit", methods=["POST"])
@require_auth
@require_consent("jobseeker_core")
def event_fit(event_id: str):
    """会前适配评估（决策层）：我的能力/技能和这场匹不匹配，决定是否关注。

    Body 可选: { "resume_text": "...", "resume_id": "..." }；
    缺省时按 在线简历 → 最新附件简历 兜底。

    数据源：本场已登记企业（jobfair_event_companies，行业分布）+
    本场已发布 JD（企业名命中本场登记企业的持久化岗位，现拿现算）。

    本地词元重合打分（不走 LLM、不耗配额、可反复调用）；
    企业未登记 / 岗位未发布时返回对应阶段性结论，不报错。
    """
    data = request.get_json(silent=True) or {}
    user_id = str(g.user_id)

    try:
        db = _db()
        with db.get_conn() as conn:
            event = conn.execute(
                "SELECT id, name, status FROM jobfair_events WHERE id = ?", (event_id,)
            ).fetchone()
            if not event:
                return jsonify(error="not_found", message="招聘会不存在"), 404
            if dict(event)["status"] == "closed":
                return jsonify(error="forbidden", message="招聘会已结束"), 403
            event_companies = _load_event_companies(conn, event_id)
    except Exception as e:
        logger.error("jobfair fit event load failed: %s", e)
        return jsonify(error="db_error", message="招聘会读取失败"), 500

    event_dict = dict(event)
    companies_registered = len(event_companies)
    if companies_registered == 0:
        return jsonify(
            event={"id": event_id, "name": event_dict["name"], "status": event_dict["status"]},
            companies_registered=0,
            industries=[],
            jobs_published=0,
            verdict="no_exhibitors",
            message="本场尚未登记参会企业，暂无法评估",
        )

    # 行业分布（未标注行业的单列一类，不丢失计数）。
    industry_counter: dict[str, int] = {}
    for c in event_companies:
        key = (c.get("industry") or "").strip() or "未标注"
        industry_counter[key] = industry_counter.get(key, 0) + 1
    industries = [
        {"industry": k, "count": v}
        for k, v in sorted(industry_counter.items(), key=lambda kv: -kv[1])
    ]

    event_jobs = _load_event_jobs(event_companies)
    jobs_published = len(event_jobs)

    if jobs_published == 0:
        return jsonify(
            event={"id": event_id, "name": event_dict["name"], "status": event_dict["status"]},
            companies_registered=companies_registered,
            industries=industries,
            jobs_published=0,
            verdict="jobs_pending",
            message=(
                f"本场已登记 {companies_registered} 家企业（{len(industries)} 类行业），"
                "岗位尚未发布，暂无法计算技能重合度"
            ),
        )

    resume_text, resume_source = _resolve_fit_resume(data, user_id)
    if not resume_text:
        return jsonify(
            error="empty_resume",
            message="简历内容为空，请先完善在线简历或上传附件简历后再评估",
        ), 422

    resume_tokens = _fit_tokens(resume_text)
    scored: list[dict] = []
    for job in event_jobs:
        jd_tokens = _fit_tokens(
            f"{job.get('title') or ''} {job.get('description') or ''}"
        )
        pct, matched = _overlap_pct(resume_tokens, jd_tokens)
        scored.append({"job": job, "pct": pct, "matched": matched})

    scored.sort(key=lambda s: (-s["pct"], str(s["job"].get("id") or "")))
    best = scored[0]
    skill_overlap_pct = best["pct"]
    matched_keywords: list[str] = []
    for token in best["matched"]:
        if token not in matched_keywords:
            matched_keywords.append(token)
        if len(matched_keywords) >= _MATCHED_KEYWORDS_LIMIT:
            break

    if skill_overlap_pct >= 60:
        verdict = "recommended"
        advice = "建议关注"
    elif skill_overlap_pct >= 30:
        verdict = "worth_watch"
        advice = "可以关注"
    else:
        verdict = "low_fit"
        advice = "适配度一般"

    top_jobs = [
        {
            "job_id": s["job"].get("id") or "",
            "title": s["job"].get("title") or "",
            "company": s["job"].get("company") or "",
            "overlap_pct": s["pct"],
        }
        for s in scored[:_TOP_JOBS_LIMIT]
    ]

    logger.info(
        "jobfair fit event=%s user=%s companies=%s jobs=%s overlap=%s verdict=%s",
        event_id, user_id, companies_registered, jobs_published, skill_overlap_pct, verdict,
    )
    return jsonify(
        event={"id": event_id, "name": event_dict["name"], "status": event_dict["status"]},
        companies_registered=companies_registered,
        industries=industries,
        jobs_published=jobs_published,
        resume_source=resume_source,
        skill_overlap_pct=skill_overlap_pct,
        matched_keywords=matched_keywords,
        top_jobs=top_jobs,
        verdict=verdict,
        message=(
            f"本场已登记 {companies_registered} 家企业、{jobs_published} 个岗位，"
            f"与您技能重合度 {skill_overlap_pct}%，{advice}"
        ),
    )
