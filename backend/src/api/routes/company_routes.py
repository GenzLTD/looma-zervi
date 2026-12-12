"""
Companies routes blueprint (jobfair-ui-alignment T015).
Ownership: szbenyx

Endpoints:
  GET  /v1/companies               - 参会企业列表
                                     Query: ?q=名称/展位号&attendance=online_offline|online_only&page=&page_size=
                                     Returns: companies[], counts{online_offline,online_only}, total, has_more
  GET  /v1/companies/<id>/jobs     - 企业岗位联动（复用 jobs 富化：attendance 筛选 + 计数 + favorite/applied）
  POST /v1/companies/seed-demo     - 演示企业数据（dev/testing/admin，幂等按名称去重）
"""
import logging
import uuid

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth, optional_auth

logger = logging.getLogger("looma.companies")
company_bp = Blueprint("companies", __name__)

# 演示企业（名称与 MOCK_JOBS / persisted jobs 的 company 字段对齐，保证企业→岗位联动有数据）
DEMO_COMPANIES = [
    {"name": "字节跳动", "booth_no": "A012", "industry": "互联网", "city": "深圳",
     "attendance": "online_offline"},
    {"name": "腾讯", "booth_no": "A015", "industry": "互联网", "city": "深圳",
     "attendance": "online_offline"},
    {"name": "华为", "booth_no": "B001", "industry": "通信", "city": "深圳",
     "attendance": "online_offline"},
    {"name": "阿里", "booth_no": "B008", "industry": "电商", "city": "杭州",
     "attendance": "online_only"},
    {"name": "美团", "booth_no": "C021", "industry": "本地生活", "city": "北京",
     "attendance": "online_offline"},
    {"name": "比亚迪", "booth_no": "C030", "industry": "新能源", "city": "深圳",
     "attendance": "online_offline"},
    {"name": "大疆", "booth_no": "D005", "industry": "智能硬件", "city": "深圳",
     "attendance": "online_only"},
]


def _db():
    """Local DatabaseManager（沿 application_routes 模式）。"""
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _company_from_row(row, favorite: bool, live_job_count: int) -> dict:
    attendance = row["attendance"] or "online_offline"
    return {
        "id": row["id"],
        "name": row["name"],
        "booth_no": row["booth_no"] or "",
        "boothNo": row["booth_no"] or "",
        "industry": row["industry"] or "",
        "city": row["city"] or "",
        "attendance": attendance,
        "job_count": live_job_count,
        "jobCount": live_job_count,
        "favorite": favorite,
    }


def _job_name_counts() -> dict:
    """岗位池 → {企业名: 岗位数}（persisted 全量聚合，回退 mock）。

    此前复用 _get_persisted_jobs()（默认 limit=50）在内存里数，
    岗位池超过 50 条后列表上绝大多数企业 jobCount 恒为 0。
    """
    from src.api.routes.jobs_routes import _count_persisted_jobs_by_company, _fallback_jobs

    counts = _count_persisted_jobs_by_company()
    if counts:
        return counts
    for j in _fallback_jobs():
        name = (j.get("company") or "").strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    return counts


@company_bp.route("", methods=["GET"], strict_slashes=False)
@company_bp.route("/", methods=["GET"], strict_slashes=False)
@optional_auth
def list_companies():
    """参会企业列表：keyword 名称/展位号模糊 + attendance 筛选 + 计数 + 分页。

    counts 基于关键词过滤后的全量（不受 attendance 筛选影响），与 /v1/jobs 行为一致。
    """
    q = (request.args.get("q") or "").strip().lower()
    attendance = (request.args.get("attendance") or "").strip()
    user_id = g.get("user_id")
    is_guest = g.get("user_tier") == "guest"

    rows = []
    favs: set[str] = set()
    try:
        db = _db()
        with db.get_conn() as conn:
            rows = conn.execute(
                "SELECT id, name, booth_no, industry, city, attendance FROM companies ORDER BY name"
            ).fetchall()
            if user_id and not is_guest:
                for r in conn.execute(
                    """SELECT target_id FROM favorites
                       WHERE user_id = ? AND fav_type = 'company'""",
                    (str(user_id),),
                ).fetchall():
                    favs.add(str(r["target_id"]))
    except Exception as e:
        logger.warning("companies list lookup failed: %s", e)
        return jsonify(
            companies=[],
            counts={"online_offline": 0, "online_only": 0},
            total=0,
            page=1,
            page_size=50,
            has_more=False,
        )

    name_counts = _job_name_counts()

    # 1. 关键词过滤（名称 / 展位号）
    keyword_matched = []
    for row in rows:
        if q:
            name = (row["name"] or "").lower()
            booth = (row["booth_no"] or "").lower()
            if q not in name and q not in booth:
                continue
        keyword_matched.append(row)

    # 2. 计数（关键词过滤后、attendance 过滤前）
    counts = {"online_offline": 0, "online_only": 0}
    enriched = []
    for row in keyword_matched:
        att = row["attendance"] or "online_offline"
        if att == "online_only":
            counts["online_only"] += 1
        elif att == "online_offline":
            counts["online_offline"] += 1
        enriched.append(row)

    # 3. attendance 筛选
    if attendance in ("online_offline", "online_only"):
        filtered = [r for r in enriched if (r["attendance"] or "online_offline") == attendance]
    else:
        filtered = enriched

    # 4. 分页
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = min(100, max(1, int(request.args.get("page_size", 50))))
    except (TypeError, ValueError):
        page_size = 50
    start = (page - 1) * page_size
    sliced = filtered[start:start + page_size]
    has_more = start + page_size < len(filtered)

    items = [
        _company_from_row(r, str(r["id"]) in favs, name_counts.get((r["name"] or "").strip(), 0))
        for r in sliced
    ]
    return jsonify(
        companies=items,
        counts=counts,
        total=len(filtered),
        page=page,
        page_size=page_size,
        has_more=has_more,
    )


@company_bp.route("/<company_id>/jobs", methods=["GET"])
@optional_auth
def company_jobs(company_id: str):
    """企业岗位联动：该企业名下岗位（persisted 优先，回退 mock），
    复用 jobs 富化（attendance 筛选 + 计数 + favorite/applied 状态位）。"""
    from src.api.routes.jobs_routes import _enrich_and_filter, _paginate

    try:
        db = _db()
        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT id, name FROM companies WHERE id = ?", (company_id,)
            ).fetchone()
    except Exception as e:
        logger.warning("company lookup failed: %s", e)
        return jsonify(error="db_error", message="企业查询失败"), 500

    if not row:
        return jsonify(error="not_found", message="企业不存在"), 404

    company_name = row["name"] or ""
    q = (request.args.get("q") or "").strip().lower()

    from src.api.routes.jobs_routes import _get_persisted_jobs_by_company, _fallback_jobs

    matched = _get_persisted_jobs_by_company(company_name)
    if not matched:
        # 岗位表为空（未灌库）时才回退演示岗位；有库就不拿 mock 冒充
        matched = [j for j in _fallback_jobs() if (j.get("company") or "") == company_name]
    if q:
        matched = [
            j for j in matched
            if q in (j.get("title") or "").lower()
            or q in (j.get("description") or "").lower()
            or q in " ".join(j.get("tags") or [])
        ]

    attendance = (request.args.get("attendance") or "").strip()
    enriched, counts = _enrich_and_filter(matched, attendance)
    sliced, page, page_size, has_more = _paginate(enriched)
    return jsonify(
        company={"id": row["id"], "name": company_name},
        jobs=sliced,
        counts=counts,
        total=len(enriched),
        page=page,
        page_size=page_size,
        has_more=has_more,
    )


def _allow_seed_demo() -> bool:
    """Admin always; non-production (dev/testing) also allowed for local demos."""
    if g.get("user_role") == "admin":
        return True
    flask_env = (current_app.config.get("FLASK_ENV") or "").lower()
    if flask_env in ("development", "testing"):
        return True
    if current_app.config.get("TESTING"):
        return True
    return False


@company_bp.route("/seed-demo", methods=["POST"])
@require_auth
def seed_demo_companies():
    """Persist demo companies (idempotent by name).

    Body optional: ``{"companies": [{name, booth_no, industry, city, attendance}] }``
    — defaults to DEMO_COMPANIES（名称与演示岗位对齐，保证联动有数据）。
    Production: admin only. Free / non-admin on production → 403.
    """
    if not _allow_seed_demo():
        return jsonify(error="forbidden", message="仅开发/测试环境或管理员可注入演示数据"), 403

    data = request.get_json(silent=True) or {}
    incoming = data.get("companies") or DEMO_COMPANIES
    inserted = 0
    try:
        db = _db()
        name_counts = _job_name_counts()
        with db.get_conn() as conn:
            for c in incoming:
                name = str(c.get("name") or "").strip()
                if not name:
                    continue
                existing = conn.execute(
                    "SELECT id FROM companies WHERE name = ?", (name,)
                ).fetchone()
                if existing:
                    continue
                conn.execute(
                    """INSERT INTO companies (id, name, booth_no, industry, city, attendance, job_count)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(uuid.uuid4()),
                        name,
                        str(c.get("booth_no") or ""),
                        str(c.get("industry") or ""),
                        str(c.get("city") or ""),
                        str(c.get("attendance") or "online_offline"),
                        name_counts.get(name, 0),
                    ),
                )
                inserted += 1
    except Exception as e:
        logger.error("seed-demo companies failed: %s", e)
        return jsonify(error="seed_failed", message=str(e)), 500

    logger.info("seed-demo companies inserted=%s", inserted)
    return jsonify(inserted=inserted, total=len(incoming)), 201
