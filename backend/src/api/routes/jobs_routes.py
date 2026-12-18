"""
Jobs routes blueprint.
Ownership: szbenyx

Endpoints:
  GET  /v1/jobs/          - List jobs (alias of /list, for HarmonyOS)
  GET  /v1/jobs/list      - List persisted jobs (fallback to mock)
                            Query: ?attendance=online_offline|online_only&page=1&page_size=50
                            Returns: jobs[], total, page, page_size, has_more
                            （非招聘会场景 SQL 级分页，total 为全量计数；
                             招聘会场景另有 counts{online_offline,online_only}）
  GET  /v1/jobs/search    - Search jobs by keyword
                            Query: ?q=前端&location=深圳&attendance=...&page=&page_size=
  GET  /v1/jobs/recommend - AI-recommended jobs for current user
  GET  /v1/jobs/<job_id>  - Get job detail by ID
  POST /v1/jobs/upload    - Upload JD file (PDF/DOCX), auto-parsed via MarkItDown + LLM
  POST /v1/jobs/parse     - Parse plain job description text to structured data
  POST /v1/jobs/match     - Match resume to job listings via multi-dimension LLM scoring
"""
import functools
import io
import json
import logging
import time
import uuid
from datetime import datetime, timezone, timedelta
from typing import Iterable

from flask import Blueprint, request, jsonify, current_app, g

from src.config import is_overseas_region
from src.thomas_core.auth.decorators import require_auth, optional_auth
from src.api import seeking
from src.thomas_core.compliance.consent import require_consent
from src.thomas_core.quota import consume_with_boost, RESOURCE_JOB_MATCH, build_upgrade_hint

logger = logging.getLogger("looma.jobs")
jobs_bp = Blueprint("jobs", __name__)

_SHA_TZ = timezone(timedelta(hours=8))


def _now_iso() -> str:
    return datetime.now(_SHA_TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def _quota_exceeded_response(tier: str):
    upgrade = build_upgrade_hint(tier, 0)
    return jsonify(error="quota_exceeded", message="当日职位匹配配额已用尽", upgrade=upgrade), 429


# ── Trust Bridge: record match results as trust memory ──

def _record_match_trust(user_id: str, matches: list[dict]):
    """Record job match interaction as trust_memories.
    Bridges the gap between 'matching behaviour' and 'trust profile'.
    """
    if not user_id or not matches:
        return
    try:
        from src.db.manager import DatabaseManager
        from src.agents.trust_agent import generate_attestations

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)

        top = matches[0]
        db.insert_trust_memory(
            user_id=user_id,
            session_type="match",
            session_id=f"job_match_{user_id}",
            memory_content={
                "top_job": top.get("title", ""),
                "top_company": top.get("company", ""),
                "top_score": top.get("scores", {}).get("overall", 0),
                "matched_skills": top.get("matched_skills", []),
                "total_jobs_matched": len(matches),
            },
            memory_level=1,
        )
        generate_attestations(user_id, db)
        logger.info("trust_bridge: match trust recorded for %s (top: %s, score: %s)",
                     user_id, top.get("title"), top.get("scores", {}).get("overall"))
    except Exception as e:
        logger.warning("trust_bridge: match trust recording skipped for %s: %s", user_id, e)


# ── Mock jobs (fallback when no persisted jobs) ──
MOCK_JOBS = [
    {"id": "j1", "title": "前端开发工程师", "company": "字节跳动", "location": "深圳",
     "salary_range": "25-40K", "description": "负责抖音前端开发，React/Vue"},
    {"id": "j2", "title": "Python 后端开发", "company": "腾讯", "location": "深圳",
     "salary_range": "20-35K", "description": "微服务架构开发，FastAPI/Django"},
    {"id": "j3", "title": "AI 算法工程师", "company": "华为", "location": "深圳",
     "salary_range": "30-50K", "description": "NLP/推荐系统算法研发"},
    {"id": "j4", "title": "产品经理", "company": "阿里", "location": "杭州",
     "salary_range": "25-45K", "description": "电商产品规划与迭代"},
    {"id": "j5", "title": "数据分析师", "company": "美团", "location": "北京",
     "salary_range": "20-30K", "description": "业务数据分析与可视化"},
]


def _is_overseas_deploy() -> bool:
    """SG/US regions skip mainland demo job fixtures.

    与 LLM 区域策略同源：缺失 DEPLOY_REGION 按境内 CN 处理（保留国内演示岗位），
    不再各自 ``or "US"`` 造成同一缺失变量被相反解释（见 owner 复核 §15 H1）。
    """
    return is_overseas_region(current_app.config.get("DEPLOY_REGION"))


def _fallback_jobs() -> list[dict]:
    if _is_overseas_deploy():
        return []
    return MOCK_JOBS


def _persist_job(
    *,
    user_id: str,
    title: str,
    file_path: str,
    file_size: int,
    parsed: dict | None,
    markdown: str,
    source: str,
) -> str:
    """Persist a job document with a stable job_id in metadata; return job_id."""
    from src.db.manager import DatabaseManager

    job_id = str(uuid.uuid4())
    parsed_out = dict(parsed or {})
    parsed_out["id"] = job_id
    if not parsed_out.get("source"):
        parsed_out["source"] = source

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    db = DatabaseManager(db_path)
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO documents (title, file_path, doc_type, file_size, metadata, status, created_at)
               VALUES (?, ?, ?, ?, ?, 'processed', ?)""",
            (
                title or parsed_out.get("title") or "未命名职位",
                file_path,
                "job",
                file_size,
                json.dumps(
                    {
                        "job_id": job_id,
                        "parsed": parsed_out,
                        "markdown": markdown,
                        "user_id": user_id,
                        "source": source,
                    },
                    ensure_ascii=False,
                ),
                _now_iso(),
            ),
        )
    return job_id


def _job_from_row(r) -> dict:
    meta = json.loads(r["metadata"] or "{}")
    parsed = meta.get("parsed") or {}
    job_id = meta.get("job_id") or parsed.get("id") or f"doc-{r['id']}"
    # Prefer full source markdown for matching when richer than LLM summary
    summary = parsed.get("description") or ""
    markdown = meta.get("markdown") or ""
    description = markdown if len(markdown) >= len(summary) else summary
    if isinstance(description, str) and len(description) > 4000:
        description = description[:4000]
    return {
        "id": job_id,
        "title": parsed.get("title") or r["title"],
        "company": parsed.get("company") or meta.get("company") or "",
        "location": parsed.get("location") or "",
        "salary_range": parsed.get("salary_range") or "",
        "description": description,
        "requirements": parsed.get("requirements") or [],
        "tags": parsed.get("tags") or [],
        "posted_at": parsed.get("posted_at") or r["created_at"],
        "url": parsed.get("url") or "",
        "source": parsed.get("source") or meta.get("source") or "upload",
    }


def _get_persisted_jobs(limit: int | None = None, offset: int = 0) -> list[dict]:
    """Read persisted jobs from DB（默认全量，显式传 limit 才分页）。

    created_at 大量同值（批量导入）时以 id 作并列打破项，保证分页跨页不串行、
    顺序可重现。

    默认值曾是 limit=50，但各调用方（企业→岗位、搜索、推荐、收藏/投递反查、
    岗位详情回退）都是「在池里按条件找」，并非「只看最新 50 条」。106 实测：
    池内 3416 条时，企业→岗位只覆盖 33/929 家企业、搜索 13 条实际是 50 条窗口
    里的 13 条。故默认改为全量，分页由显式传 limit/offset 的调用方负责。
    """
    try:
        from src.db.manager import DatabaseManager

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)
        sql = """SELECT id, title, file_path, doc_type, file_size, metadata, created_at
                   FROM documents WHERE doc_type = 'job' AND status = 'processed'
                   ORDER BY created_at DESC, id DESC"""
        params: list = []
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params = [limit, offset]
        with db.get_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_job_from_row(r) for r in rows]
    except Exception as e:
        logger.warning(f"Failed to read persisted jobs: {e}")
        return []


def _count_persisted_jobs() -> int:
    """persisted 岗位总数（分页响应的 total 用，不受 limit/offset 影响）。"""
    try:
        from src.db.manager import DatabaseManager

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)
        with db.get_conn() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM documents WHERE doc_type = 'job' AND status = 'processed'"
                ).fetchone()[0]
            )
    except Exception as e:
        logger.warning(f"Failed to count persisted jobs: {e}")
        return 0


# metadata 里企业名的双路径（导入写 $.parsed.company、上传可能写 $.company）。
# 只作 SQL 片段常量使用，企业名一律走参数绑定，不拼接用户输入。
_JOB_COMPANY_SQL = (
    "COALESCE(json_extract(metadata, '$.parsed.company'), json_extract(metadata, '$.company'))"
)


def _get_persisted_jobs_by_company(company: str, limit: int = 1000, offset: int = 0) -> list[dict]:
    """按企业名取岗位（企业名下沉到 SQL，不限「最新 N 条」窗口）。

    此前 company_routes.company_jobs 复用 _get_persisted_jobs() 的默认 limit=50，
    再在内存里按企业名过滤：岗位池一旦超过 50 条，就只有最近 50 条对应的企业
    能查到岗位。106 实测 3416 条岗位 / 929 家企业，命中率约 5%。
    """
    name = (company or "").strip()
    if not name:
        return []
    try:
        from src.db.manager import DatabaseManager

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)
        with db.get_conn() as conn:
            rows = conn.execute(
                f"""SELECT id, title, file_path, doc_type, file_size, metadata, created_at
                    FROM documents
                    WHERE doc_type = 'job' AND status = 'processed'
                      AND {_JOB_COMPANY_SQL} = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT ? OFFSET ?""",
                (name, limit, offset),
            ).fetchall()
        return [_job_from_row(r) for r in rows]
    except Exception as e:
        logger.warning(f"Failed to read persisted jobs by company: {e}")
        return []


def _count_persisted_jobs_by_company() -> dict[str, int]:
    """岗位池 → {企业名: 岗位数}（SQL 聚合，全量口径）。

    与 _get_persisted_jobs_by_company 同源：企业列表的 jobCount 也必须是全量计数，
    否则列表显示 0、点进去却有岗位（同一处 50 条窗口造成的两副面孔）。
    """
    try:
        from src.db.manager import DatabaseManager

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)
        with db.get_conn() as conn:
            rows = conn.execute(
                f"""SELECT {_JOB_COMPANY_SQL} AS company, COUNT(*) AS n
                    FROM documents
                    WHERE doc_type = 'job' AND status = 'processed'
                    GROUP BY company"""
            ).fetchall()
        return {
            (r["company"] or "").strip(): int(r["n"])
            for r in rows
            if (r["company"] or "").strip()
        }
    except Exception as e:
        logger.warning(f"Failed to count persisted jobs by company: {e}")
        return {}


def _get_persisted_job_by_id(job_id: str) -> dict | None:
    """按 id 全表查单个岗位（不再只局限最新 50 条，分页任意页的详情都查得到）。

    job_id 存在 metadata JSON 里（$.job_id / $.parsed.id 均可，导入与上传两种
    来源都覆盖）；json_extract 走 SQLite JSON1。metadata 缺 job_id 时
    _job_from_row 会合成 "doc-<rowid>" 形式的 id，此处对这种旧形态回退按
    documents.id 查。
    """
    try:
        from src.db.manager import DatabaseManager

        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        db = DatabaseManager(db_path)
        with db.get_conn() as conn:
            row = conn.execute(
                """SELECT id, title, file_path, doc_type, file_size, metadata, created_at
                   FROM documents
                   WHERE doc_type = 'job' AND status = 'processed'
                     AND (json_extract(metadata, '$.job_id') = ?
                          OR json_extract(metadata, '$.parsed.id') = ?)
                   LIMIT 1""",
                (job_id, job_id),
            ).fetchone()
            if row is None and job_id.startswith("doc-") and job_id[4:].isdigit():
                row = conn.execute(
                    """SELECT id, title, file_path, doc_type, file_size, metadata, created_at
                       FROM documents
                       WHERE doc_type = 'job' AND status = 'processed' AND id = ?
                       LIMIT 1""",
                    (int(job_id[4:]),),
                ).fetchone()
        return _job_from_row(row) if row else None
    except Exception as e:
        logger.warning(f"Failed to read persisted job {job_id}: {e}")
        return None


# ── Endpoints ──


def _db_local():
    """Local DatabaseManager（招聘会富化查询用，沿 application_routes 模式）。"""
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _jobfair_company_map() -> dict[str, dict]:
    """companies 表 → {name: row}（招聘会富化与匹配现场优先共用）。"""
    comp_by_name: dict[str, dict] = {}
    try:
        db = _db_local()
        with db.get_conn() as conn:
            for r in conn.execute(
                "SELECT id, name, booth_no, attendance FROM companies"
            ).fetchall():
                comp_by_name[r["name"]] = dict(r)
    except Exception as e:
        logger.warning("jobfair companies lookup skipped: %s", e)
    return comp_by_name


def _jobfair_scene_requested() -> bool:
    """展位、收藏和线上线下计数只在招聘会开关打开且调用方点名该场景时附加。"""
    if not current_app.config.get("JOBFAIR_ENABLED"):
        return False
    scene = (request.args.get("scene") or "").strip().lower()
    attendance = (request.args.get("attendance") or "").strip()
    return scene == "jobfair" or attendance in ("online_offline", "online_only")


def _jobfair_verify_gate() -> bool:
    """QCC 主体甄别放行条件（产品约定）：登录 + 已授权 jobseeker_core + 有在线简历。

    此前列表对任何调用来者都批量打 QCC：106 上池子 3416 条 / 929 家企业时，
    单次请求要甄别 24 家（单家实测 0.18~0.88s），首屏稳定 6s 以上，且把付费
    数据源当公共接口用。按约定改成只对「已登录 + 已授权 + 已填在线简历」的
    用户放行实时甄别；其余一律只读缓存（company_verified 给缓存值或 false），
    列表不再等外部 API。
    """
    uid = g.get("user_id")
    if not uid or g.get("user_tier") == "guest":
        return False
    try:
        from src.thomas_core.compliance.consent import get_consent_manager

        if not get_consent_manager().check(str(uid), "jobseeker_core"):
            return False
    except Exception as e:
        logger.warning("jobfair verify gate consent check failed: %s", e)
        return False
    try:
        db = _db_local()
        with db.get_conn() as conn:
            row = conn.execute(
                """SELECT 1 FROM online_resumes
                   WHERE user_id = ? AND doc IS NOT NULL AND TRIM(doc) NOT IN ('', '{}')""",
                (str(uid),),
            ).fetchone()
        return bool(row)
    except Exception as e:
        logger.warning("jobfair verify gate resume check failed: %s", e)
        return False


def _verify_jobfair_companies(
    comp_by_name: dict[str, dict],
    company_names: Iterable[str],
    allow_network: bool = True,
) -> dict[str, dict]:
    """企业主体甄别（复用 QCC 官方链路）：

    只甄别岗位中出现且已登记参会的企业；「已核实」= 统一社会信用代码
    非空且登记状态在营。QCC 查不到或不可用一律未核实——不走大模型
    估测兜底，大模型结果不能作为主体已核实的依据，也不参与优先级。

    allow_network=False 时只读缓存，未命中的企业标 skipped（不发起外呼）。
    """
    targets = sorted({(n or "").strip() for n in company_names} & set(comp_by_name.keys()))
    if not targets:
        return {}
    try:
        from src.credit.jobfair_verify import verify_companies_for_jobfair

        return verify_companies_for_jobfair(targets, allow_network=allow_network)
    except Exception as e:
        logger.warning("jobfair company verify skipped: %s", e)
        return {}


def _jobfair_priority_sort(jobs: list[dict]) -> list[dict]:
    """现场优先策略（稳定排序）：

    1. 线下参会（attendance == online_offline）优先——这是「现场优先」的本义，
       且不依赖外部数据源，任何用户、任何缓存状态下都成立；
    2. 同为线下时，QCC 已核实的排前。

    此前只看「已核实且线下」，导致甄别被闸门挡住时（或缓存未命中时）整张
    列表退化为导入顺序，与产品意图不符。
    """
    def _rank(j: dict) -> tuple[int, int]:
        on_site = (j.get("attendance") or "") == "online_offline"
        return (0 if on_site else 1, 0 if j.get("company_verified") else 1)

    return sorted(jobs, key=_rank)


def _enrich_and_filter(
    jobs: list[dict], attendance_filter: str = "", allow_verify_network: bool | None = None
) -> tuple[list[dict], dict]:
    """招聘会富化（T013，US2）：

    1. 按 company 名关联 companies 表 → 补 attendance / booth_no(boothNo) / company_id(companyId)；
    2. 企业主体甄别（QCC 复用链路）→ 补 company_verified 标注（放行条件见
       _jobfair_verify_gate：登录 + 已授权 + 有在线简历；否则只读缓存不外呼）；
    3. 统计线上线下计数（counts 基于全量富化结果，不受 attendance 筛选影响）；
    4. 已登录用户补 favorite / applied 状态位（未登录返回 False）；
    5. attendance 筛选（online_offline | online_only）。
    """
    user_id = g.get("user_id")
    is_guest = g.get("user_tier") == "guest"

    comp_by_name = _jobfair_company_map()
    favs: set[str] = set()
    applied: set[str] = set()
    try:
        db = _db_local()
        with db.get_conn() as conn:
            if user_id and not is_guest:
                for r in conn.execute(
                    """SELECT target_id FROM favorites
                       WHERE user_id = ? AND fav_type = 'job'""",
                    (str(user_id),),
                ).fetchall():
                    favs.add(str(r["target_id"]))
                for r in conn.execute(
                    """SELECT job_id FROM applications
                       WHERE seeker_user_id = ? AND status = 'submitted'""",
                    (str(user_id),),
                ).fetchall():
                    applied.add(str(r["job_id"]))
    except Exception as e:
        logger.warning("jobfair enrich lookup skipped: %s", e)

    allow_network = _jobfair_verify_gate() if allow_verify_network is None else allow_verify_network
    verification = _verify_jobfair_companies(
        comp_by_name, (j.get("company") or "" for j in jobs), allow_network=allow_network
    )

    counts = {"online_offline": 0, "online_only": 0}
    enriched: list[dict] = []
    for src in jobs:
        # 复制后再附加招聘会字段，避免改写产品岗位对象（含进程内 MOCK_JOBS）。
        j = dict(src)
        company = j.get("company") or ""
        comp = comp_by_name.get(company)
        attendance = (comp or {}).get("attendance") or ""
        booth = (comp or {}).get("booth_no") or ""
        j["attendance"] = attendance
        j["booth_no"] = booth
        j["boothNo"] = booth
        j["company_id"] = (comp or {}).get("id") or ""
        j["companyId"] = j["company_id"]
        j["company_verified"] = bool(verification.get(company, {}).get("verified"))
        j["favorite"] = str(j.get("id") or "") in favs
        j["applied"] = str(j.get("id") or "") in applied
        if attendance == "online_only":
            counts["online_only"] += 1
        elif attendance == "online_offline":
            counts["online_offline"] += 1
        enriched.append(j)

    if attendance_filter in ("online_offline", "online_only"):
        filtered = [j for j in enriched if j["attendance"] == attendance_filter]
    else:
        filtered = enriched
    return _jobfair_priority_sort(filtered), counts


def _page_params() -> tuple[int, int]:
    """page/page_size 参数解析：默认 1/50，page_size 上限 100；非法值回退默认。"""
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = min(100, max(1, int(request.args.get("page_size", 50))))
    except (TypeError, ValueError):
        page_size = 50
    return page, page_size


def _paginate(items: list[dict]) -> tuple[list[dict], int, int, bool]:
    """page/page_size 分页；返回 (切片, page, page_size, has_more)。"""
    page, page_size = _page_params()
    start = (page - 1) * page_size
    sliced = items[start:start + page_size]
    has_more = start + page_size < len(items)
    return sliced, page, page_size, has_more


@jobs_bp.route("/list", methods=["GET"])
@optional_auth
def list_jobs():
    """List available jobs: persisted first, then mock fallback.

    默认保持产品岗位列表。scene=jobfair 或 attendance 筛选才做招聘会富化。
    非招聘会场景做 SQL 级分页（page/page_size，默认 1/50、上限 100），
    total 为 persisted 全量计数（非本页条数）；无 persisted 数据时回退 mock。
    """
    if not _jobfair_scene_requested():
        page, page_size = _page_params()
        total = _count_persisted_jobs()
        if total:
            source = _get_persisted_jobs(limit=page_size, offset=(page - 1) * page_size)
        else:
            source = _fallback_jobs()
            total = len(source)
        return jsonify(
            jobs=source,
            total=total,
            page=page,
            page_size=page_size,
            has_more=page * page_size < total,
        )

    # 招聘会场景必须覆盖整个岗位池：counts、attendance 筛选、以及「企业→岗位」
    # 的可见性都依赖全量。_get_persisted_jobs() 默认已改为全量，不再走 50 条窗口。
    # 106 实测：池内 3416 条岗位，旧默认只取 50 条 → total 报 50、仅 33 家企业可见
    # 岗位，其余 96% 的企业点进「查看岗位」是空的。甄别侧有 _MAX_VERIFY_PER_CALL
    # 限流与 TTL 缓存，全量取数不会把 QCC 打满。
    persisted = _get_persisted_jobs()
    source = persisted if persisted else _fallback_jobs()

    attendance = (request.args.get("attendance") or "").strip()
    filtered, counts = _enrich_and_filter(source, attendance)
    sliced, page, page_size, has_more = _paginate(filtered)

    return jsonify(
        jobs=sliced,
        total=len(filtered),
        counts=counts,
        page=page,
        page_size=page_size,
        has_more=has_more,
    )


@jobs_bp.route("/upload", methods=["POST"])
@optional_auth
def upload_job():
    """Upload a job description file (PDF/DOCX) for AI parsing.

    Pipeline: MarkItDown binary→Markdown → LLM structured extraction → persist → return.
    Accepts multipart/form-data with field name ``file``.
    """
    user_id = g.get("user_id", "guest-anon")

    if "file" not in request.files:
        return jsonify(error="bad_request", message="未检测到上传文件"), 400

    file = request.files["file"]
    if not file or not file.filename:
        return jsonify(error="bad_request", message="文件名称为空"), 400

    filename = file.filename
    allowed = {".pdf", ".docx", ".doc", ".txt", ".md"}
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if f".{ext}" not in allowed:
        return jsonify(error="bad_request", message=f"不支持的文件格式: .{ext}，支持: {', '.join(allowed)}"), 400

    # Read file bytes
    try:
        content = file.read()
    except Exception as e:
        return jsonify(error="read_failed", message=f"文件读取失败: {e}"), 400

    if not content:
        return jsonify(error="read_failed", message="文件内容为空"), 400

    # Step 1: MarkItDown conversion (PDF/DOCX → Markdown)
    try:
        from src.ingest.markitdown_convert import UnsupportedDocumentFormat, bytes_to_markdown

        markdown = bytes_to_markdown(content, filename=filename)
    except UnsupportedDocumentFormat as e:
        logger.warning("Job upload rejected (%s): %s", e.code, e)
        return jsonify(error="convert_failed", hint=e.code, message=str(e)), 422
    except Exception as e:
        logger.error(f"MarkItDown conversion failed for {filename}: {e}")
        err_text = str(e)
        if "No converter attempted" in err_text or "not supported" in err_text.lower():
            return jsonify(
                error="convert_failed",
                hint="legacy_doc_unsupported",
                message=(
                    f"「{filename}」无法解析。若为旧版 Word（.doc），请另存为 .docx 或 PDF 后重试；"
                    "若已是 .docx/.pdf，请检查文件是否损坏。"
                ),
            ), 422
        return jsonify(error="convert_failed", message=f"文档解析失败（{filename} 格式未识别或文件损坏）"), 422

    if not markdown or not markdown.strip():
        return jsonify(error="convert_failed", message="文档内容为空，无法提取文字"), 422

    # Step 2: LLM structured extraction
    try:
        from src.agents.document_agents import DocumentAnalysisError, run_document_analysis

        parsed = run_document_analysis("job", markdown)
    except DocumentAnalysisError as e:
        logger.error(f"Job extraction {e.code}: {e.message}")
        return jsonify(
            parsed=None,
            markdown=markdown,
            filename=filename,
            error=e.message,
            hint="resume_not_jd" if e.code == "parse_failed" else e.code,
        ), 200
    except Exception as e:
        logger.error(f"LLM extraction failed for job: {e}")
        return jsonify(
            parsed=None,
            markdown=markdown,
            filename=filename,
            error=f"结构化提取失败: {e}",
        ), 200

    if not parsed:
        logger.warning(f"LLM returned empty result for job upload, filename={filename}, markdown_len={len(markdown)}")
        return jsonify(
            parsed=None,
            markdown=markdown,
            filename=filename,
            error="结构化提取失败: LLM 未能返回有效的 JD 解析结果，请确认上传的是职位描述文件（非简历）。如需上传简历请使用「简历解析」功能。",
            hint="resume_not_jd",
        ), 200

    # Step 3: Persist to DB (stable job_id in metadata)
    job_id = None
    try:
        path_key = f"upload/{uuid.uuid4().hex}/{filename}"
        job_id = _persist_job(
            user_id=user_id,
            title=parsed.get("title") or filename,
            file_path=path_key,
            file_size=len(content),
            parsed=parsed,
            markdown=markdown,
            source="upload",
        )
        parsed = {**parsed, "id": job_id, "source": parsed.get("source") or "upload"}
    except Exception as e:
        logger.warning(f"Failed to persist job: {e}")

    return jsonify(
        parsed=parsed,
        markdown=markdown,
        filename=filename,
        job_id=job_id,
    )


@jobs_bp.route("/parse", methods=["POST"])
@optional_auth
def parse_job():
    """Parse plain job description text, persist to job pool, return structured data."""
    data = request.get_json() or {}
    text = data.get("text", "").strip()
    user_id = g.get("user_id", "guest-anon")

    if not text:
        return jsonify(error="bad_request", message="请输入职位描述文本"), 400

    try:
        from src.agents.document_agents import run_document_analysis
        parsed = run_document_analysis("job", text)
        if parsed is None:
            return jsonify(error="parse_failed", message="职位解析未返回结果"), 500
    except Exception as e:
        return jsonify(error="parse_failed", message=str(e)), 500

    job_id = None
    try:
        path_key = f"parse/{uuid.uuid4().hex}.txt"
        job_id = _persist_job(
            user_id=user_id,
            title=parsed.get("title") or "粘贴解析职位",
            file_path=path_key,
            file_size=len(text.encode("utf-8")),
            parsed=parsed,
            markdown=text,
            source="paste",
        )
        parsed = {**parsed, "id": job_id, "source": parsed.get("source") or "paste"}
    except Exception as e:
        logger.warning(f"Failed to persist parsed job: {e}")

    return jsonify(parsed=parsed, job_id=job_id, markdown=text)


def _jobfair_match_requested(data: dict) -> bool:
    """POST /match 的招聘会场景判定（body.scene；默认匹配不进这条路径）。"""
    if not current_app.config.get("JOBFAIR_ENABLED"):
        return False
    return (data.get("scene") or "").strip().lower() == "jobfair"


def _apply_jobfair_match_priority(matches: list[dict]) -> list[dict]:
    """招聘会匹配的现场优先策略（只标注 + 稳定重排，不改写分数）。

    企查查已核实（统一社会信用代码非空且在营）且线下参会的企业排前；
    未核实、纯线上或查不到的一律保持管线原序，不抬优先级。
    """
    comp_by_name = _jobfair_company_map()
    # /match 本身已 @require_consent("jobseeker_core") 且请求体自带简历文本，
    # 结果集是 top-N（企业数少），保留实时甄别；列表侧才需要按 gate 限制外呼量。
    verification = _verify_jobfair_companies(
        comp_by_name, (m.get("company") or "" for m in matches), allow_network=True
    )

    def _on_site_verified(match: dict) -> bool:
        company = match.get("company") or ""
        comp = comp_by_name.get(company)
        verified = bool(verification.get(company, {}).get("verified"))
        on_site = (comp or {}).get("attendance") == "online_offline"
        return verified and on_site

    for m in matches:
        company = m.get("company") or ""
        comp = comp_by_name.get(company)
        m["company_verified"] = bool(verification.get(company, {}).get("verified"))
        m["on_site"] = (comp or {}).get("attendance") == "online_offline"
        m["on_site_priority"] = _on_site_verified(m)

    # 与列表侧同一口径：线下参会优先，其次已核实（甄别被缓存挡住时仍有确定性次序）
    return sorted(
        matches,
        key=lambda m: (0 if m.get("on_site") else 1, 0 if m.get("company_verified") else 1),
    )


def _persist_fair_match_report(
    *,
    user_id: str,
    resume_text: str,
    resume_id_in: str,
    matches: list[dict],
    funnel: dict,
    scene: str,
    top_n: int,
) -> str | None:
    """撮合结果落 match_reports（report_type='fair_match'）。

    契约（fair_match.v1.json）：rank_order 1..N 连续（rank_start=1）、metadata
    带 funnel/scene 快照、回读走 GET /v1/match-reports/<report_id>。
    落库失败不阻断响应（report_id 返回 null），只记日志。
    """
    try:
        from src.reports.match_report_manager import MatchReportManager

        scores = [float((m.get("scores") or {}).get("overall") or 0) for m in matches]
        report = MatchReportManager(current_app._db).create_report(
            user_id=user_id,
            resume_text=resume_text,
            matches=matches,
            title=f"招聘会撮合推荐 · Top {len(matches)}",
            summary=(
                f"漏斗撮合 {funnel.get('hard_filtered', 0)} 岗过滤 → "
                f"LLM 精评 {funnel.get('llm_scored', 0)} 岗，推荐 Top {len(matches)}。"
            ),
            resume_id=resume_id_in,
            extra_meta={
                "report_type": "fair_match",
                "pipeline_version": "fair_match_v1",
                "funnel": funnel,
                "scene": scene,
                "top_n": top_n,
                "max_score": max(scores) if scores else 0,
                "avg_score": round(sum(scores) / len(scores), 1) if scores else 0,
            },
            rank_start=1,
        )
        report_id = report["id"]
    except Exception as e:
        logger.warning("fair match report persist skipped for %s: %s", user_id, e)
        return None

    try:
        from src.thomas_core.compliance.audit import AuditLogger

        AuditLogger().log_from_request(
            actor=user_id,
            action="report_generate",
            resource_type="match_report",
            resource_id=report_id,
            metadata={"total_jobs": len(matches), "report_type": "fair_match"},
        )
    except Exception as e:
        logger.warning("fair match report audit skipped: %s", e)
    return report_id


def _fair_mode_gate(fn):
    """fair 模式登录门（fair_match.v1.json：未登录 → 401）。

    装在 require_consent 内层之外（先于 consent 执行）：无 job_id 且无
    job_description 即撮合请求，游客先拦 401 unauthorized；否则游客会被
    consent 拦成 403 consent_required，与契约的 401 语义不符。
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        data = request.get_json(silent=True) or {}
        fair_request = not (data.get("job_id") or "").strip() and not (
            data.get("job_description") or ""
        ).strip()
        if fair_request:
            uid = g.get("user_id")
            tier = g.get("user_tier")
            if not uid or uid == "guest-anon" or tier == "guest":
                return jsonify(error="unauthorized", message="撮合推荐需登录后使用"), 401
        return fn(*args, **kwargs)

    return wrapper


@jobs_bp.route("/match", methods=["POST"])
@optional_auth
@_fair_mode_gate
@require_consent("jobseeker_core")
def job_match():
    """Match a resume to job listings via multi-dimension LLM scoring.

    Accepts JSON body:
      - resume_text:        resume content (resume_text 或 resume_id 二选一)
      - resume_id:          optional — 服务端按归属校验后取简历全文
      - resume_external_id: optional — 稳定引用替代 resume_id（resume_identity.v1；优先级 resume_text > resume_id > resume_external_id）
      - job_id:             optional — match against a single persisted job
      - job_description:    optional — match against ad-hoc job text
      - scene:              optional — "jobfair" 开启现场优先策略（需 JOBFAIR_ENABLED）
      - top_n:              fair mode only — 1..20，默认 20
      - city:               fair mode only — L0 硬过滤（job.location 包含匹配）
      - attendance:         fair mode only — online_offline | online_only（companies 富化）

    fair mode（撮合，fair_match.v1.json）：无 job_id 且无 job_description 时进入。
    要求登录；漏斗 L0 硬过滤→L1 预排→L2 LLM top-K→L3 Top-N；响应含
    report_id/funnel，报告可经 GET /v1/match-reports/<report_id> 回读。
    """
    data = request.get_json() or {}
    user_id = g.get("user_id", "guest-anon")
    tier = g.get("user_tier", "guest")
    # 静默期、场次未开放、或不是本场求职者时，不读简历。
    window = seeking.require_window(_db_local(), user_id)
    if isinstance(window, tuple):
        payload, status = window
        return jsonify(payload), status
    resume_text = data.get("resume_text", "").strip()
    resume_id_in = (data.get("resume_id") or "").strip()
    # resume_identity.v1: resume_external_id 可替代 resume_id（优先级 resume_text > resume_id > resume_external_id）
    resume_external_id_in = (data.get("resume_external_id") or "").strip()

    # fair mode（招聘会撮合推荐，contracts/jobs/fair_match.v1.json）：
    # 无 job_id 且无 job_description 即撮合模式——游客已在 _fair_mode_gate 拦 401。
    # 旧全库路径（_get_persisted_jobs() 全量喂逐岗串行 LLM，3418 岗 ≈2.7h）
    # 由漏斗管道取代。
    fair_mode = not (data.get("job_id") or "").strip() and not (
        data.get("job_description") or ""
    ).strip()
    fair_top_n = 20
    fair_city = ""
    fair_attendance = ""
    if fair_mode:
        raw_top_n = data.get("top_n")
        try:
            fair_top_n = int(raw_top_n) if raw_top_n is not None else 20
        except (TypeError, ValueError):
            return jsonify(error="bad_request", message="top_n 必须为整数"), 400
        if not 1 <= fair_top_n <= 20:
            return jsonify(error="bad_request", message="top_n 取值范围 1..20"), 400
        fair_city = (data.get("city") or "").strip()
        fair_attendance = (data.get("attendance") or "").strip()
        if fair_attendance and fair_attendance not in ("online_offline", "online_only"):
            return jsonify(
                error="bad_request",
                message="attendance 仅支持 online_offline | online_only",
            ), 400

    # HarmonyOS 主链路：允许只传 resume_id / resume_external_id，服务端按归属校验后取简历全文
    if not resume_text and (resume_id_in or resume_external_id_in):
        db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
        from src.db.manager import DatabaseManager
        db = DatabaseManager(db_path)
        try:
            with db.get_conn() as conn:
                if resume_id_in:
                    row = conn.execute(
                        """SELECT id, metadata FROM documents
                           WHERE id = ? AND doc_type = 'resume'
                             AND json_extract(metadata, '$.user_id') = ?""",
                        (resume_id_in, user_id),
                    ).fetchone()
                else:
                    row = conn.execute(
                        """SELECT id, metadata FROM documents
                           WHERE doc_type = 'resume'
                             AND json_extract(metadata, '$.user_id') = ?
                             AND json_extract(metadata, '$.external_id') = ?
                           ORDER BY id LIMIT 1""",
                        (user_id, resume_external_id_in),
                    ).fetchone()
        except Exception as e:
            logger.error(f"Failed to load resume {resume_id_in or resume_external_id_in}: {e}")
            row = None
        if row is None:
            return jsonify(error="not_found", message="简历不存在"), 404
        resume_id_in = str(row["id"])
        meta = json.loads(row["metadata"] or "{}")
        resume_text = (meta.get("markdown") or "").strip()
        if not resume_text:
            return jsonify(error="bad_request", message="简历内容为空"), 400

    if not resume_text:
        return jsonify(error="bad_request", message="resume_text required"), 400

    # Determine job source before consuming quota
    target_jobs = []
    job_id_filter = data.get("job_id", "").strip()
    adhoc_description = data.get("job_description", "").strip()

    if adhoc_description:
        # Match against a single ad-hoc job description (optional structured hints)
        adhoc_title = (data.get("job_title") or "").strip()
        adhoc_company = (data.get("job_company") or "").strip()
        target_jobs = [{
            "id": "adhoc",
            "title": adhoc_title,
            "company": adhoc_company,
            "location": (data.get("job_location") or "").strip(),
            "salary_range": (data.get("job_salary_range") or "").strip(),
            "description": adhoc_description,
        }]
    elif job_id_filter:
        # Match against a single persisted job
        persisted = _get_persisted_jobs()
        target_jobs = [j for j in persisted if j["id"] == job_id_filter]
        if not target_jobs:
            # Try mock
            target_jobs = [j for j in _fallback_jobs() if j["id"] == job_id_filter]
        if not target_jobs:
            return jsonify(error="not_found", message=f"职位 {job_id_filter} 不存在"), 404
    else:
        # fair mode 取池：全量 persisted（漏斗在管道内做，不再逐岗串行 LLM）
        # 选定招聘会时只保留本场已登记企业的岗位，不用演示职位填满。
        persisted = _get_persisted_jobs()
        if window.get("companies") is None:
            target_jobs = persisted if persisted else _fallback_jobs()
        else:
            target_jobs = persisted
    target_jobs = seeking.jobs_in_window(window, target_jobs)
    if fair_attendance and target_jobs:
        # attendance 过滤需要 companies 表富化（L0 硬过滤的 job.attendance 来源）
        comp_by_name = _jobfair_company_map()
        for j in target_jobs:
            j["attendance"] = (
                (comp_by_name.get(j.get("company") or "") or {}).get("attendance") or ""
            )
    if window.get("companies") is not None and not target_jobs:
        return jsonify(
            matches=[],
            total_evaluated=0,
            session="active",
            window=window.get("kind"),
            event_id=window.get("event_id"),
            message="这场招聘会没有可匹配的岗位。",
        ), 200

    if not target_jobs:
        no_jobs_body = dict(
            error="no_jobs",
            message="暂无职位可匹配：请先在「上传JD」解析/上传职位，或指定 job_description",
            matches=[],
            total_evaluated=0,
        )
        if fair_mode:
            no_jobs_body["funnel"] = {"hard_filtered": 0, "pre_ranked": 0, "llm_scored": 0}
        return jsonify(**no_jobs_body), 400

    # Quota check
    quota_result = consume_with_boost(user_id, tier, RESOURCE_JOB_MATCH)
    if not quota_result["ok"]:
        return _quota_exceeded_response(tier)

    try:
        if fair_mode:
            from src.pipeline.job_match_pipeline import run_fair_match_pipeline

            matches, funnel = run_fair_match_pipeline(
                resume_text,
                target_jobs,
                top_n=fair_top_n,
                city=fair_city,
                attendance=fair_attendance,
            )
            total = funnel["llm_scored"]
            if not matches:
                return jsonify(
                    error="no_jobs",
                    message="筛选条件下暂无可匹配职位，可调整 city/attendance 后重试",
                    matches=[],
                    total_evaluated=0,
                    funnel=funnel,
                ), 400
        else:
            from src.pipeline.job_match_pipeline import run_job_match_pipeline

            matches, total = run_job_match_pipeline(
                resume_text=resume_text,
                jobs=target_jobs,
            )
            funnel = None

        # ── Trust Bridge: record match interaction ──
        if user_id and user_id != "guest-anon" and matches:
            _record_match_trust(user_id, matches)
            # Timeline: job match scan（非 fair 路径；fair 落报告后用真实 report_id 记）
            if not fair_mode:
                try:
                    from src.timeline.events import record_match_scan
                    scores = [
                        float(m.get("overall_score") or m.get("match_score") or 0)
                        for m in matches
                    ]
                    record_match_scan(
                        current_app._db,
                        user_id,
                        report_id=f"jobs_match_{user_id}_{int(time.time())}",
                        total_jobs=total,
                        max_score=max(scores) if scores else 0.0,
                        avg_score=(sum(scores) / len(scores)) if scores else 0.0,
                        pipeline_version="jobs_match",
                        has_resume_id=False,
                    )
                except Exception as e:
                    logger.warning("timeline: match_scan skipped for %s: %s", user_id, e)

        # 招聘会现场优先：仅 scene=jobfair 且开关打开时标注并重排，分数不动。
        if matches and _jobfair_match_requested(data):
            matches = _apply_jobfair_match_priority(matches)

        report_id = None
        if fair_mode:
            # rank 在 jobfair 重排后赋值：1..N 连续无空档（契约判据）
            for idx, m in enumerate(matches, 1):
                m["rank"] = idx
            report_id = _persist_fair_match_report(
                user_id=user_id,
                resume_text=resume_text,
                resume_id_in=resume_id_in,
                matches=matches,
                funnel=funnel or {},
                scene=(data.get("scene") or "").strip(),
                top_n=fair_top_n,
            )
            try:
                from src.timeline.events import record_match_scan

                scores = [
                    float((m.get("scores") or {}).get("overall") or 0) for m in matches
                ]
                record_match_scan(
                    current_app._db,
                    user_id,
                    report_id=report_id or f"fair_match_{user_id}_{int(time.time())}",
                    total_jobs=total,
                    max_score=max(scores) if scores else 0.0,
                    avg_score=(sum(scores) / len(scores)) if scores else 0.0,
                    pipeline_version="fair_match_v1",
                    has_resume_id=bool(resume_id_in),
                )
            except Exception as e:
                logger.warning("timeline: fair match_scan skipped for %s: %s", user_id, e)

        if fair_mode:
            return jsonify(
                matches=matches,
                total_evaluated=total,
                funnel=funnel,
                report_id=report_id,
            )
        return jsonify(matches=matches, total_evaluated=total)
    except Exception as e:
        logger.exception("Job match failed")
        return jsonify(error="match_failed", message=str(e)), 500


# ── HarmonyOS 对齐端点 ──


@jobs_bp.route("/", methods=["GET"], strict_slashes=False)
@optional_auth
def list_jobs_root():
    """List available jobs (HarmonyOS alias for /list)."""
    return list_jobs()


@jobs_bp.route("/search", methods=["GET"])
@optional_auth
def search_jobs():
    """Search jobs by keyword query parameter.

    Query: ?q=前端&location=深圳&page=1&size=20
    """
    q = (request.args.get("q") or "").strip().lower()
    location = (request.args.get("location") or "").strip().lower()
    if not _jobfair_scene_requested() and not q and not location:
        return list_jobs()

    persisted = _get_persisted_jobs()
    source = persisted if persisted else _fallback_jobs()

    filtered = []
    for j in source:
        title = (j.get("title") or "").lower()
        company = (j.get("company") or "").lower()
        desc = (j.get("description") or "").lower()
        loc = (j.get("location") or "").lower()
        tags_text = " " .join(j.get("tags") or []) if j.get("tags") else ""

        matches = True
        if q:
            matches = q in title or q in company or q in desc or q in tags_text
        if matches and location:
            matches = location in loc

        if matches:
            filtered.append(j)

    if not _jobfair_scene_requested():
        return jsonify(jobs=filtered, total=len(filtered))

    attendance = (request.args.get("attendance") or "").strip()
    enriched, counts = _enrich_and_filter(filtered, attendance)
    sliced, page, page_size, has_more = _paginate(enriched)
    return jsonify(
        jobs=sliced,
        total=len(enriched),
        counts=counts,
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


@jobs_bp.route("/seed-demo", methods=["POST"])
@require_auth
def seed_demo_jobs():
    """Persist demo jobs owned by the current user (for HR apply visibility).

    Idempotent: skips job_ids that already exist in documents.
    Body optional: ``{ "jobs": [ {id,title,company,...} ] }`` — defaults to MOCK_JOBS.

    Production: admin only. Free / non-admin on production → 403.
    Development / testing: any authenticated user (local HR demos + pytest).
    """
    if not _allow_seed_demo():
        return jsonify(
            error="forbidden",
            message="seed-demo requires admin role in production",
        ), 403

    user_id = str(g.user_id)
    data = request.get_json(silent=True) or {}
    raw_jobs = data.get("jobs") if isinstance(data.get("jobs"), list) else MOCK_JOBS

    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    db = DatabaseManager(db_path)
    created = []
    skipped = []

    with db.get_conn() as conn:
        existing_ids = set()
        for r in conn.execute(
            "SELECT metadata FROM documents WHERE doc_type = 'job'"
        ).fetchall():
            try:
                meta = json.loads(r["metadata"] or "{}")
            except json.JSONDecodeError:
                continue
            jid = meta.get("job_id") or (meta.get("parsed") or {}).get("id")
            if jid:
                existing_ids.add(str(jid))

        for j in raw_jobs:
            job_id = str(j.get("id") or uuid.uuid4())
            if job_id in existing_ids:
                skipped.append(job_id)
                continue
            title = j.get("title") or "未命名职位"
            parsed = {
                "id": job_id,
                "title": title,
                "company": j.get("company") or "",
                "location": j.get("location") or "",
                "salary_range": j.get("salary_range") or "",
                "description": j.get("description") or "",
                "source": "seed-demo",
            }
            file_path = f"job/{user_id}/{job_id}.md"
            conn.execute(
                """INSERT INTO documents
                   (title, file_path, doc_type, file_size, metadata, status, created_at)
                   VALUES (?, ?, 'job', ?, ?, 'processed', ?)""",
                (
                    title,
                    file_path,
                    len((j.get("description") or "").encode("utf-8")),
                    json.dumps(
                        {
                            "job_id": job_id,
                            "parsed": parsed,
                            "markdown": j.get("description") or title,
                            "user_id": user_id,
                            "source": "seed-demo",
                        },
                        ensure_ascii=False,
                    ),
                    _now_iso(),
                ),
            )
            created.append(job_id)
            existing_ids.add(job_id)

    return jsonify(
        created=created,
        skipped=skipped,
        total_created=len(created),
        owner_user_id=user_id,
    )


# 注意：/recommend 与 /seeking/* 必须注册在 /<job_id> 之前，否则会被当成 job_id。
@jobs_bp.route("/seeking/windows", methods=["GET"])
@require_auth
def seeking_windows():
    """可选窗口：个人求职期，以及本人作为求职者、且当前开放的招聘会。"""
    return jsonify(windows=seeking.list_windows(_db_local(), g.user_id))


@jobs_bp.route("/seeking/start", methods=["POST"])
@require_auth
@require_consent("jobseeker_core")
def seeking_start():
    """打开一个窗口。不带 event_id 是个人求职期；带 event_id 只进入那场招聘会。"""
    data = request.get_json(silent=True) or {}
    event_id = str(data.get("event_id") or "").strip() or None
    db = _db_local()
    if event_id:
        checked = seeking.check_event(db, g.user_id, event_id)
        if isinstance(checked, tuple):
            payload, status = checked
            return jsonify(payload), status
        window = checked
    else:
        window = {"kind": "personal", "event_id": None, "name": "个人求职期"}
    seeking.start(db, g.user_id, event_id)
    return jsonify(
        session="active",
        active=True,
        window=window["kind"],
        event_id=window["event_id"],
        event_name=window["name"],
    )


@jobs_bp.route("/seeking/stop", methods=["POST"])
@require_auth
def seeking_stop():
    """离开匹配：求职会话结束。同意记录可以还在，静默期不再读简历。"""
    seeking.stop(_db_local(), g.user_id)
    return jsonify(session="ended", active=False)


@jobs_bp.route("/seeking/status", methods=["GET"])
@require_auth
def seeking_status():
    db = _db_local()
    session = seeking.current_session(db, g.user_id)
    event = seeking.describe_event(db, session["event_id"]) if session["active"] else None
    return jsonify(
        session="active" if session["active"] else "ended",
        active=session["active"],
        window="event" if event else ("personal" if session["active"] else None),
        event_id=event["event_id"] if event else None,
        event_name=event["name"] if event else ("个人求职期" if session["active"] else None),
    )


@jobs_bp.route("/recommend", methods=["GET"])
@require_auth
@require_consent("jobseeker_core")
def recommend_jobs():
    """会话内推荐：只用动作记录和 JD 需求。不读简历，不写投递，不发面试。"""
    user_id = g.user_id
    db = _db_local()
    window = seeking.require_window(db, user_id)
    if isinstance(window, tuple):
        payload, status = window
        return jsonify(payload), status
    try:
        limit = int(request.args.get("limit") or 10)
    except ValueError:
        limit = 10
    limit = max(1, min(limit, 100))
    signal = seeking.collect_signals(db, user_id)
    ranked = seeking.rank_jobs(seeking.jobs_in_window(window, _get_persisted_jobs()), signal, limit)
    if not signal.strip():
        message = "还没有可用的动作记录或 JD 需求，不会改用简历全文。"
    elif not ranked:
        message = "没有与已有动作或 JD 需求重合的岗位。"
    else:
        message = ""
    return jsonify(
        jobs=ranked,
        total=len(ranked),
        limit=limit,
        session="active",
        window=window.get("kind"),
        event_id=window.get("event_id"),
        message=message,
    )


@jobs_bp.route("/<job_id>", methods=["GET"])
@optional_auth
def job_detail(job_id: str):
    """Get job detail by ID (HarmonyOS JobDetailPage).

    先按 id 全表查（JSON1），再回退最新 50 条 + mock——分页任意页的岗位
    详情都能返回 200，不依赖列表当前切片。
    """
    hit = _get_persisted_job_by_id(job_id)
    if hit:
        return jsonify(job=hit)

    persisted = _get_persisted_jobs()
    source = persisted if persisted else _fallback_jobs()

    for j in source:
        if j.get("id") == job_id:
            return jsonify(job=j)

    return jsonify(error="not_found", message=f"Job {job_id} not found"), 404
