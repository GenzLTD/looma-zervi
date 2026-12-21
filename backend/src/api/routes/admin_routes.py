"""
Admin dashboard routes — aggregated stats for admin panel.
Ownership: Jason

Endpoints:
  GET  /v1/admin/stats        - Full admin dashboard metrics (users, activity, system)
  GET  /v1/admin/funnel       - Funnel conversion stats
  GET  /v1/admin/narrative    - Narrative/Phase 0 metrics
  GET  /v1/admin/health       - Enhanced system health (admin view)
"""
import logging
import time
import os
import sys
import platform

from flask import Blueprint, request, jsonify, current_app, g, render_template

from src.thomas_core.auth.decorators import require_auth

logger = logging.getLogger("looma.admin")

admin_bp = Blueprint("admin", __name__)


def _require_admin():
    """Check that the current user is an admin; return error response or None."""
    if g.get("user_role") != "admin":
        return jsonify(error="forbidden", message="admin only"), 403
    return None


def _get_db():
    return current_app._db


# ── 清理测试账号（外键安全删除）──

@admin_bp.route("/admin/test-accounts/purge", methods=["POST"])
@require_auth
def admin_purge_test_accounts():
    """删除测试域名下的账号及其全部依赖行（admin only）。

    安全约束（任一不满足即拒绝，故不可能误删真人账号）：
      * 后缀必须在 manager.TEST_EMAIL_SUFFIXES 白名单内；
      * 永不触碰 BETA_USERS 里 seed 的账号（删了会被重新 seed，属白删）；
      * 用户存在任一 paid / refunded 订单时拒绝（PaidOrderBlockedError，
        对齐 Stripe 不允许删除有支付历史的客户），该用户整单跳过、
        不连坐其余账号——先走 /admin/test-orders/purge 清订单再删用户。

    Body（都可选）::

        {"suffixes": ["@test.local"], "dry_run": true}

    返回 ``{"purged": n, "failed": n, "blocked": n, "deleted": {table: rows}}``。
    """
    err = _require_admin()
    if err:
        return err

    from src.db.manager import BETA_USERS, TEST_EMAIL_SUFFIXES

    body = request.get_json(silent=True) or {}
    raw = body.get("suffixes") or list(TEST_EMAIL_SUFFIXES)
    if not isinstance(raw, list) or not raw:
        return jsonify(error="bad_request", message="suffixes 需为非空数组"), 400

    suffixes = []
    for item in raw:
        s = str(item).strip().lower()
        if not s.startswith("@"):
            s = "@" + s
        suffixes.append(s)

    disallowed = [s for s in suffixes if s not in TEST_EMAIL_SUFFIXES]
    if disallowed:
        return jsonify(
            error="bad_request",
            message="仅允许清理测试域名后缀",
            disallowed=disallowed,
            allowed=list(TEST_EMAIL_SUFFIXES),
        ), 400

    seeded = {u["email"].strip().lower() for u in BETA_USERS}
    db = _get_db()
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id, email FROM users WHERE email IS NOT NULL"
        ).fetchall()

    targets = [
        (r["id"], r["email"])
        for r in rows
        if r["email"].strip().lower() not in seeded
        and any(r["email"].strip().lower().endswith(s) for s in suffixes)
    ]

    # paid 订单明细（dry_run 与实跑都要透出，运维据此决定先清哪些订单）
    paid_blocked = []
    for uid, email in targets:
        paid_orders = db.list_paid_orders(uid)
        if paid_orders:
            paid_blocked.append(
                {"user_id": uid, "email": email, "paid_orders": paid_orders}
            )

    if body.get("dry_run"):
        return jsonify(
            dry_run=True,
            matched=len(targets),
            eligible=len(targets) - len(paid_blocked),
            blocked_by_paid=len(paid_blocked),
            blocked_details=paid_blocked[:20],
            suffixes=suffixes,
        )

    deleted, failures, blocked = {}, [], []
    for uid, email in targets:
        try:
            result = db.delete_user(uid)
        except Exception as exc:  # noqa: BLE001 — 单个失败不应中断整批
            from src.db.manager import PaidOrderBlockedError

            if isinstance(exc, PaidOrderBlockedError):
                blocked.append({"user_id": uid, "email": email,
                                "paid_orders": exc.orders})
            else:
                logger.warning("purge test account %s failed: %s", uid, exc)
                failures.append({"user_id": uid, "error": str(exc)})
            continue
        for table, n in result["deleted"].items():
            deleted[table] = deleted.get(table, 0) + n

    purged = len(targets) - len(failures) - len(blocked)
    logger.info(
        "admin %s purged %d test accounts (failed=%d, blocked_by_paid=%d)",
        g.user_id, purged, len(failures), len(blocked),
    )
    return jsonify(
        purged=purged,
        failed=len(failures),
        blocked_by_paid=len(blocked),
        blocked_details=blocked[:20],
        errors=failures[:10],
        deleted=deleted,
    )


# ── 清理测试订单（按订单维度，不动用户）──

@admin_bp.route("/admin/test-orders/purge", methods=["POST"])
@require_auth
def admin_purge_test_orders():
    """按 out_trade_no 前缀清理测试订单（admin only，**不触碰 users**）。

    用于在不动用户账号的前提下清掉测试订单（如 LOOMA-WIN-* 零元单、
    灰度残留 pending 单）——与 test-accounts/purge 的 paid 护栏配套：
    先清订单，再删用户。

    Body::

        {
          "prefixes": ["LOOMA-WIN-"],        # 必填，防全表扫
          "statuses": ["pending", "expired"], # 可选，默认 pending+expired；
                                              # 传 paid/refunded 直接 400
          "zero_amount_only": false,          # 可选，true 时只清零元单
          "dry_run": true                     # 可选，默认 false
        }

    返回 ``{"matched": n, "deleted": n, "orders": [...],
    "skipped_non_purgeable": n}``。
    """
    err = _require_admin()
    if err:
        return err

    body = request.get_json(silent=True) or {}
    prefixes = body.get("prefixes")
    if not isinstance(prefixes, list) or not prefixes:
        return jsonify(
            error="bad_request",
            message="prefixes 必填（非空数组）——按订单清理不允许无前缀全表扫",
        ), 400

    statuses = body.get("statuses")
    if statuses is not None and (not isinstance(statuses, list) or not statuses):
        return jsonify(error="bad_request", message="statuses 需为非空数组或省略"), 400

    db = _get_db()
    try:
        result = db.purge_test_orders(
            prefixes=prefixes,
            statuses=statuses,
            zero_amount_only=bool(body.get("zero_amount_only")),
            dry_run=bool(body.get("dry_run")),
        )
    except ValueError as exc:
        return jsonify(error="bad_request", message=str(exc)), 400

    logger.info(
        "admin %s purged test orders by prefix %s (matched=%d deleted=%d)",
        g.user_id, prefixes, result["matched"], result["deleted"],
    )
    return jsonify(**result)


# ── Full admin stats ──

@admin_bp.route("/admin/stats", methods=["GET"])
@require_auth
def admin_stats():
    """Aggregated admin dashboard metrics."""
    err = _require_admin()
    if err:
        return err

    db = _get_db()
    stats = db.get_admin_stats()
    return jsonify(stats)


# ── Funnel stats ──

@admin_bp.route("/admin/funnel", methods=["GET"])
@require_auth
def admin_funnel():
    """Funnel conversion stats with configurable time window."""
    err = _require_admin()
    if err:
        return err

    days = int(request.args.get("days", 30))
    days = max(1, min(days, 90))
    db = _get_db()
    stats = db.get_funnel_stats(days=days)
    return jsonify(stats)


# ── Narrative / Phase 0 metrics ──

@admin_bp.route("/admin/narrative", methods=["GET"])
@require_auth
def admin_narrative():
    """Aggregated Phase 0 narrative metrics."""
    err = _require_admin()
    if err:
        return err

    db = _get_db()
    stats = db.get_narrative_stats()
    return jsonify(stats)


# ── Enhanced health check (admin only) ──

@admin_bp.route("/admin/health", methods=["GET"])
@require_auth
def admin_health():
    """Enhanced system health with DB stats, Python version, uptime."""
    err = _require_admin()
    if err:
        return err

    db = _get_db()

    # DB stats
    with db.get_conn() as conn:
        try:
            page_count = conn.execute("PRAGMA page_count").fetchone()[0]
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
            db_size_mb = round((page_count * page_size) / (1024 * 1024), 2)
        except Exception:
            db_size_mb = 0

        try:
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        except Exception:
            journal_mode = "unknown"

        # Table counts
        tables = {}
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall():
            tname = row["name"]
            try:
                cnt = conn.execute(
                    f"SELECT COUNT(*) as cnt FROM [{tname}]"
                ).fetchone()["cnt"]
            except Exception:
                cnt = -1
            tables[tname] = cnt

    # Config info
    config = current_app.config
    env = config.get("FLASK_ENV", config.get("ENV", "unknown"))

    # 与公开 /health 同一套判断：看提供方顺序和密钥是否配置，不回传密钥。
    from src.config import resolve_llm_provider_order

    llm_order_raw = config.get("LLM_PROVIDER_ORDER") or resolve_llm_provider_order()
    llm_order = [
        p.strip().lower()
        for p in str(llm_order_raw).split(",")
        if p.strip()
    ] or ["deepseek"]
    llm_provider = llm_order[0]
    has_deepseek = bool((config.get("DEEPSEEK_API_KEY") or os.getenv("DEEPSEEK_API_KEY") or "").strip())
    has_openai = bool((config.get("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip())
    llm_configured = (
        (llm_provider == "deepseek" and has_deepseek)
        or (llm_provider == "openai" and has_openai)
        or llm_provider == "ollama"
        or has_deepseek
        or has_openai
    )
    if llm_provider == "deepseek":
        embedding_model = config.get("DEEPSEEK_MODEL") or os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"
    elif llm_provider == "openai":
        embedding_model = config.get("OPENAI_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-3.5-turbo"
    elif llm_provider == "ollama":
        embedding_model = config.get("OLLAMA_MODEL") or os.getenv("OLLAMA_MODEL") or "ollama"
    else:
        embedding_model = llm_provider

    # Process uptime
    try:
        proc_start = os.stat("/proc/1/cmdline").st_ctime if os.path.exists("/proc/1/cmdline") else 0
    except Exception:
        proc_start = 0

    return jsonify({
        "status": "ok",
        "service": "looma-backend",
        "environment": env,
        "python": {
            "version": sys.version,
            "executable": sys.executable,
        },
        "platform": platform.platform(),
        "database": {
            "size_mb": db_size_mb,
            "journal_mode": journal_mode,
            "table_counts": tables,
        },
        "llm": {
            "provider": llm_provider,
            "configured": llm_configured,
            "provider_order": llm_order,
            "embedding_model": embedding_model,
        },
        "process": {
            "pid": os.getpid(),
            "start_time": proc_start if proc_start else None,
        },
    })


# ── P1: 用户与权限管理 ──

def _admin_request_ip() -> str:
    raw = request.headers.get("X-Forwarded-For") or request.remote_addr or ""
    return raw.split(",")[0].strip()


def _admin_int_arg(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


@admin_bp.route("/admin/users", methods=["GET"])
@require_auth
def admin_users():
    """Pager + server-side filters for the admin user table."""
    err = _require_admin()
    if err:
        return err

    page = _admin_int_arg("page", 1, 1, 100000)
    page_size = _admin_int_arg("page_size", 50, 1, 100)
    status = request.args.get("status") or "active"
    if status not in ("active", "deleted", "all"):
        status = "active"
    if status == "all":
        status = None

    return jsonify(_get_db().get_admin_users(
        q=request.args.get("q"),
        role=request.args.get("role"),
        tier=request.args.get("tier"),
        status=status,
        page=page,
        page_size=page_size,
    ))


@admin_bp.route("/admin/users/<user_id>", methods=["GET"])
@require_auth
def admin_user_detail(user_id):
    err = _require_admin()
    if err:
        return err

    detail = _get_db().get_admin_user_detail(user_id)
    if not detail:
        return jsonify(error="not_found", message="user not found"), 404
    return jsonify(detail)


@admin_bp.route("/admin/users/<user_id>", methods=["PATCH"])
@require_auth
def admin_user_update(user_id):
    """Role/tier-only update. Password/email are deliberately not editable here."""
    err = _require_admin()
    if err:
        return err

    payload = request.get_json(silent=True) or {}
    changes = {k: payload.get(k) for k in ("role", "tier") if k in payload}
    if not changes:
        return jsonify(error="bad_request", message="only role/tier can be updated"), 400
    if any(not isinstance(v, str) or not v.strip() for v in changes.values()):
        return jsonify(error="bad_request", message="role/tier must be non-empty strings"), 400

    result = _get_db().update_admin_user(
        user_id,
        changes.get("role"),
        changes.get("tier"),
        g.user_id,
        _admin_request_ip(),
        request.headers.get("User-Agent", ""),
    )
    error = result.get("error")
    if error == "not_found":
        return jsonify(error="not_found", message="user not found"), 404
    if error == "invalid_value":
        return jsonify(error="bad_request", message="invalid role or tier"), 400
    if error == "no_change":
        return jsonify(error="no_change", message="nothing changed"), 400
    if error == "last_admin":
        return jsonify(error="last_admin", message="cannot demote the last active admin"), 409

    logger.info(
        "admin %s updated user %s: %s -> %s",
        g.user_id, user_id, result["before"], result["after"],
    )
    return jsonify({"ok": True, "user_id": user_id, **result})


@admin_bp.route("/admin/users/<user_id>/consents", methods=["GET"])
@require_auth
def admin_user_consents(user_id):
    err = _require_admin()
    if err:
        return err

    limit = _admin_int_arg("limit", 50, 1, 200)
    return jsonify({
        "user_id": user_id,
        "consents": _get_db().get_admin_user_consents(user_id, limit=limit),
    })


@admin_bp.route("/admin/users/<user_id>/orders", methods=["GET"])
@require_auth
def admin_user_orders(user_id):
    err = _require_admin()
    if err:
        return err

    limit = _admin_int_arg("limit", 50, 1, 200)
    return jsonify({
        "user_id": user_id,
        "orders": _get_db().get_admin_user_orders(user_id, limit=limit),
    })


@admin_bp.route("/admin/audit-log", methods=["GET"])
@require_auth
def admin_audit_log():
    err = _require_admin()
    if err:
        return err

    limit = _admin_int_arg("limit", 50, 1, 200)
    logs = _get_db().get_admin_audit_logs(
        action=request.args.get("action"),
        actor=request.args.get("actor"),
        resource_type=request.args.get("resource_type"),
        resource_id=request.args.get("resource_id"),
        limit=limit,
    )
    return jsonify({"logs": logs, "count": len(logs), "limit": limit})


# ── P1: 业务对象管理（只读） ──

@admin_bp.route("/admin/companies", methods=["GET"])
@require_auth
def admin_companies():
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_companies(
        q=request.args.get("q"),
        page=_admin_int_arg("page", 1, 1, 100000),
        page_size=_admin_int_arg("page_size", 50, 1, 100),
    ))


@admin_bp.route("/admin/companies/<company_id>", methods=["GET"])
@require_auth
def admin_company_detail(company_id):
    err = _require_admin()
    if err:
        return err
    detail = _get_db().get_admin_company(company_id)
    if not detail:
        return jsonify(error="not_found", message="company not found"), 404
    return jsonify(detail)


@admin_bp.route("/admin/jobs", methods=["GET"])
@require_auth
def admin_jobs():
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_jobs(
        q=request.args.get("q"),
        status=request.args.get("status"),
        page=_admin_int_arg("page", 1, 1, 100000),
        page_size=_admin_int_arg("page_size", 50, 1, 100),
    ))


@admin_bp.route("/admin/jobs/<job_id>", methods=["GET"])
@require_auth
def admin_job_detail(job_id):
    err = _require_admin()
    if err:
        return err
    detail = _get_db().get_admin_job(job_id)
    if not detail:
        return jsonify(error="not_found", message="job not found"), 404
    return jsonify(detail)


@admin_bp.route("/admin/fairs", methods=["GET"])
@require_auth
def admin_fairs():
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_fairs(
        q=request.args.get("q"),
        status=request.args.get("status"),
        page=_admin_int_arg("page", 1, 1, 100000),
        page_size=_admin_int_arg("page_size", 50, 1, 100),
    ))


@admin_bp.route("/admin/fairs/<fair_id>", methods=["GET"])
@require_auth
def admin_fair_detail(fair_id):
    err = _require_admin()
    if err:
        return err
    detail = _get_db().get_admin_fair(fair_id)
    if not detail:
        return jsonify(error="not_found", message="fair not found"), 404
    return jsonify(detail)


@admin_bp.route("/admin/applications", methods=["GET"])
@require_auth
def admin_applications():
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_applications(
        q=request.args.get("q"),
        status=request.args.get("status"),
        job_id=request.args.get("job_id"),
        page=_admin_int_arg("page", 1, 1, 100000),
        page_size=_admin_int_arg("page_size", 50, 1, 100),
    ))


@admin_bp.route("/admin/applications/<application_id>", methods=["GET"])
@require_auth
def admin_application_detail(application_id):
    err = _require_admin()
    if err:
        return err
    detail = _get_db().get_admin_application(application_id)
    if not detail:
        return jsonify(error="not_found", message="application not found"), 404
    return jsonify(detail)


# ── P1: 客服工单台 ──

@admin_bp.route("/admin/support/summary", methods=["GET"])
@require_auth
def admin_support_summary():
    """Queue counters (by status/priority, unassigned, SLA breached)."""
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_support_summary())


@admin_bp.route("/admin/support/tickets", methods=["GET"])
@require_auth
def admin_support_tickets():
    """Paged ticket queue with server-side filters."""
    err = _require_admin()
    if err:
        return err
    return jsonify(_get_db().get_admin_support_tickets(
        q=request.args.get("q"),
        status=request.args.get("status"),
        priority=request.args.get("priority"),
        category=request.args.get("category"),
        assignee=request.args.get("assignee"),
        page=_admin_int_arg("page", 1, 1, 100000),
        page_size=_admin_int_arg("page_size", 50, 1, 100),
    ))


@admin_bp.route("/admin/support/tickets", methods=["POST"])
@require_auth
def admin_support_ticket_create():
    """Create a ticket with its opening message. SLA is derived from priority."""
    err = _require_admin()
    if err:
        return err

    payload = request.get_json(silent=True) or {}
    result = _get_db().create_admin_support_ticket(
        subject=payload.get("subject"),
        body=payload.get("body"),
        actor=g.user_id,
        user_id=payload.get("user_id"),
        category=payload.get("category") or "general",
        priority=payload.get("priority") or "normal",
        assignee_id=payload.get("assignee_id"),
        source=payload.get("source") or "admin",
        ip=_admin_request_ip(),
        user_agent=request.headers.get("User-Agent", ""),
    )
    error = result.get("error")
    if error == "invalid_value":
        return jsonify(error="bad_request", message="subject/body required; invalid category or priority"), 400
    if error in ("user_not_found", "assignee_not_found"):
        return jsonify(error=error, message=f"{error}"), 404

    logger.info("admin %s created support ticket %s", g.user_id, result["ticket"]["ticket_no"])
    return jsonify(result), 201


@admin_bp.route("/admin/support/tickets/<ticket_id>", methods=["GET"])
@require_auth
def admin_support_ticket_detail(ticket_id):
    err = _require_admin()
    if err:
        return err
    detail = _get_db().get_admin_support_ticket(ticket_id)
    if not detail:
        return jsonify(error="not_found", message="ticket not found"), 404
    return jsonify(detail)


@admin_bp.route("/admin/support/tickets/<ticket_id>", methods=["PATCH"])
@require_auth
def admin_support_ticket_update(ticket_id):
    """Update status/priority/category/assignee; every change is audited."""
    err = _require_admin()
    if err:
        return err

    payload = request.get_json(silent=True) or {}
    allowed = ("status", "priority", "category", "assignee_id")
    changes = {k: payload[k] for k in allowed if k in payload}
    if not changes:
        return jsonify(error="bad_request", message="no updatable field supplied"), 400

    result = _get_db().update_admin_support_ticket(
        ticket_id, g.user_id,
        _admin_request_ip(), request.headers.get("User-Agent", ""),
        **changes,
    )
    error = result.get("error")
    if error == "not_found":
        return jsonify(error="not_found", message="ticket not found"), 404
    if error == "assignee_not_found":
        return jsonify(error="assignee_not_found", message="assignee user not found"), 404
    if error == "invalid_value":
        return jsonify(error="bad_request", message="invalid status/priority/category"), 400
    if error == "no_change":
        return jsonify(error="no_change", message="nothing changed"), 400

    logger.info("admin %s updated support ticket %s: %s", g.user_id, ticket_id, changes)
    return jsonify(result)


@admin_bp.route("/admin/support/tickets/<ticket_id>/reply", methods=["POST"])
@require_auth
def admin_support_ticket_reply(ticket_id):
    """Append a reply. is_internal=true is a private note (no SLA response stamp)."""
    err = _require_admin()
    if err:
        return err

    payload = request.get_json(silent=True) or {}
    body = payload.get("body")
    if not isinstance(body, str) or not body.strip():
        return jsonify(error="bad_request", message="body is required"), 400

    result = _get_db().reply_admin_support_ticket(
        ticket_id, g.user_id, body,
        is_internal=bool(payload.get("is_internal")),
        actor=g.user_id,
        ip=_admin_request_ip(),
        user_agent=request.headers.get("User-Agent", ""),
    )
    if result.get("error") == "not_found":
        return jsonify(error="not_found", message="ticket not found"), 404

    logger.info("admin %s replied to support ticket %s (internal=%s)",
                g.user_id, ticket_id, bool(payload.get("is_internal")))
    return jsonify(result), 201


# ── LLM 运维面 (ServBay 风格三件套：依赖卡片 + 模型适配清单 + 24h 仪表) ──

def _require_admin_manual():
    """JWT + admin role check for routes that must NOT run @require_auth
    (the HTML shell must be openable without a token; data stays protected)."""
    from src.thomas_core.auth.jwt_handler import verify_token

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return jsonify(error="unauthorized", message="Missing or invalid Authorization header"), 401
    try:
        payload = verify_token(auth_header[7:])
    except Exception as e:
        return jsonify(error="unauthorized", message=f"Invalid token: {str(e)}"), 401
    db = _get_db()
    user = db.get_user_by_id(payload["sub"]) if db else None
    if not user:
        return jsonify(error="unauthorized", message="user not found"), 401
    if user.get("role") != "admin":
        return jsonify(error="forbidden", message="admin only"), 403
    return None


def _llm_providers_probe():
    """Probe LLM providers in LLM_PROVIDER_ORDER (shape matches app._collect_dependencies)."""
    from src.app import _probe_base
    from src.config import resolve_llm_provider_order

    config = current_app.config
    order = [
        p.strip().lower()
        for p in (config.get("LLM_PROVIDER_ORDER") or resolve_llm_provider_order()).split(",")
        if p.strip()
    ]
    out = []
    for p in order:
        if p == "deepseek":
            key = (config.get("DEEPSEEK_API_KEY") or "").strip()
            base = config.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com/v1"
            model = config.get("DEEPSEEK_MODEL") or "deepseek-chat"
        elif p == "openai":
            key = (config.get("OPENAI_API_KEY") or "").strip()
            base = config.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
            model = config.get("OPENAI_MODEL") or "gpt-3.5-turbo"
        elif p == "ollama":
            key = "local"
            base = config.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
            model = config.get("OLLAMA_MODEL") or "qwen2.5-coder:1.5b"
        else:
            out.append({"name": p, "base": "", "model": "", "status": "unknown", "cls": "bad"})
            continue
        if key and key.lower() not in ("skip", "your-deepseek-api-key", "your-openai-api-key"):
            status = _probe_base(base, key if p != "ollama" else "")
        else:
            status = "not_configured"
        cls = {"ok": "ok", "not_configured": "muted", "unreachable": "bad"}.get(status, "warn")
        out.append({"name": p, "base": base, "model": model, "status": status, "cls": cls})
    return out


@admin_bp.route("/admin/llm-ops", methods=["GET"])
def admin_llm_ops():
    """LLM 运维面：
    - 默认返回 JSON 数据（require JWT + admin role）
    - ?view=page 返回页面壳（无数据；页面 JS 带 token 拉取本端点数据并自动刷新）
    """
    from datetime import datetime

    if request.args.get("view") in ("1", "page", "html"):
        return render_template(
            "llm-ops.html",
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    err = _require_admin_manual()
    if err:
        return err

    db = _get_db()
    hours = max(1, min(int(request.args.get("hours", 24) or 24), 168))
    from src.agents.llm_catalog import LLM_MODEL_CATALOG
    from src.app import _qcc_gateway_status

    return jsonify({
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "hours": hours,
        "deps": _llm_providers_probe(),
        "qcc": _qcc_gateway_status(),
        "catalog": LLM_MODEL_CATALOG,
        "stats": db.get_llm_usage_stats(hours=hours),
    })
