"""
Online resume routes blueprint (jobfair-ui-alignment T017/T024).
Ownership: szbenyx

结构化在线简历（每用户一份，存 online_resumes 表 doc JSON 列）+ 简历评分。

Endpoints:
  GET  /v1/resume/online   - 读取当前用户结构化在线简历
                             Returns: {doc: {...}|null, last_saved_at: str|null}
  PUT  /v1/resume/online   - 全量保存（UNIQUE(user_id) upsert）
                             Body: {"doc": {basics, summary, workExperiences, projectExperiences,
                                            educations, certificates}}
                             Returns: {saved: true, last_saved_at}
  POST /v1/resume/score    - 简历评分（T024）
                             Body: {source: online|attachment, resume_id?: str}
                             Returns: {score, dimensions: [{name, score, comment}],
                                       suggestions: [str], summary, source}
                             空简历: 422 {error: empty_resume}
"""
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta

from flask import Blueprint, request, jsonify, current_app, g

from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.online_resume")
online_resume_bp = Blueprint("online_resume", __name__)

_SHA_TZ = timezone(timedelta(hours=8))

# 既定顶层键（与鸿蒙端 JfOnlineResumeDoc 对齐）
_DOC_TOP_KEYS = ("basics", "summary", "workExperiences", "projectExperiences", "educations", "certificates")
_DOC_LIST_KEYS = ("workExperiences", "projectExperiences", "educations", "certificates")
_MAX_DOC_BYTES = 200_000


def _now_iso() -> str:
    return datetime.now(_SHA_TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def _db():
    """Local DatabaseManager（沿 application_routes 模式）。"""
    from src.db.manager import DatabaseManager

    db_path = current_app.config.get("DATABASE_PATH", "data/looma.db")
    return DatabaseManager(db_path)


def _normalize_doc(doc) -> dict | None:
    """轻量归一化：只接受既定顶层键且类型正确，丢弃其余注入。"""
    if not isinstance(doc, dict):
        return None
    cleaned: dict = {}
    for key in _DOC_TOP_KEYS:
        if key not in doc:
            continue
        value = doc[key]
        if key == "basics":
            if isinstance(value, dict):
                cleaned[key] = value
        elif key == "summary":
            if isinstance(value, str):
                cleaned[key] = value[:5000]
        elif key in _DOC_LIST_KEYS:
            if isinstance(value, list):
                cleaned[key] = [item for item in value if isinstance(item, dict)][:50]
    return cleaned


@online_resume_bp.route("/online", methods=["GET"])
@require_auth
@require_consent("jobseeker_core")
def get_online_resume():
    """读取当前用户的结构化在线简历；未填写时 doc=null。"""
    try:
        db = _db()
        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT doc, last_saved_at FROM online_resumes WHERE user_id = ?",
                (str(g.user_id),),
            ).fetchone()
    except Exception as e:
        logger.error("online resume get failed: %s", e)
        return jsonify(error="db_error", message="在线简历读取失败"), 500

    if not row:
        return jsonify(doc=None, last_saved_at=None)

    try:
        doc = json.loads(row["doc"] or "{}")
    except (json.JSONDecodeError, TypeError):
        doc = {}
    return jsonify(doc=doc, last_saved_at=row["last_saved_at"])


@online_resume_bp.route("/online", methods=["PUT"])
@require_auth
@require_consent("jobseeker_core")
def save_online_resume():
    """全量保存当前用户的结构化在线简历（UNIQUE(user_id) 幂等 upsert）。"""
    data = request.get_json(silent=True) or {}
    cleaned = _normalize_doc(data.get("doc"))
    if cleaned is None:
        return jsonify(error="bad_request", message="doc 必须为结构化对象"), 400

    raw = json.dumps(cleaned, ensure_ascii=False)
    if len(raw.encode("utf-8")) > _MAX_DOC_BYTES:
        return jsonify(error="payload_too_large", message="简历内容过大，请精简后保存"), 413

    now = _now_iso()
    try:
        db = _db()
        with db.get_conn() as conn:
            conn.execute(
                """INSERT INTO online_resumes (id, user_id, doc, last_saved_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE
                   SET doc = excluded.doc, last_saved_at = excluded.last_saved_at""",
                (str(uuid.uuid4()), str(g.user_id), raw, now),
            )
    except Exception as e:
        logger.error("online resume save failed: %s", e)
        return jsonify(error="db_error", message="在线简历保存失败"), 500

    logger.info("online resume saved user=%s bytes=%s", g.user_id, len(raw))
    return jsonify(saved=True, last_saved_at=now)


# ==================== 简历评分（T024） ====================


def _load_online_resume_text(user_id: str) -> str:
    """把结构化在线简历拼成可评分文本；无内容返回空串。"""
    try:
        db = _db()
        with db.get_conn() as conn:
            row = conn.execute(
                "SELECT doc FROM online_resumes WHERE user_id = ?", (user_id,)
            ).fetchone()
    except Exception as e:
        logger.error("score: online resume load failed: %s", e)
        return ""
    if not row:
        return ""
    try:
        doc = json.loads(row["doc"] or "{}")
    except (json.JSONDecodeError, TypeError):
        return ""

    lines: list[str] = []
    basics = doc.get("basics") or {}
    head = " ".join(
        str(v) for v in (
            basics.get("name"), basics.get("phone"), basics.get("email"),
            basics.get("gender"), basics.get("birthYear"), basics.get("city"),
            basics.get("education"),
        ) if v
    )
    if head:
        lines.append(f"基本信息：{head}")
    summary = doc.get("summary")
    if isinstance(summary, str) and summary.strip():
        lines.append(f"自我评价：{summary}")
    for i, w in enumerate((doc.get("workExperiences") or [])[:10], start=1):
        if not isinstance(w, dict):
            continue
        seg = " ".join(str(v) for v in (w.get("company"), w.get("role"),
                                        w.get("startDate"), w.get("endDate")) if v)
        content = w.get("content") or ""
        lines.append(f"工作经历{i}：{seg} {content}".strip())
    for i, p in enumerate((doc.get("projectExperiences") or [])[:10], start=1):
        if not isinstance(p, dict):
            continue
        seg = " ".join(str(v) for v in (p.get("name"), p.get("role")) if v)
        content = p.get("content") or ""
        lines.append(f"项目经历{i}：{seg} {content}".strip())
    for i, e in enumerate((doc.get("educations") or [])[:10], start=1):
        if not isinstance(e, dict):
            continue
        seg = " ".join(str(v) for v in (e.get("school"), e.get("degree"),
                                        e.get("major"), e.get("period")) if v)
        lines.append(f"教育经历{i}：{seg}")
    for i, c in enumerate((doc.get("certificates") or [])[:10], start=1):
        if not isinstance(c, dict):
            continue
        seg = " ".join(str(v) for v in (c.get("name"), c.get("note")) if v)
        lines.append(f"证书荣誉{i}：{seg}")
    return "\n".join(lines)


def _load_attachment_resume_text(user_id: str, resume_id: str) -> tuple[str, str]:
    """读取附件简历文本（documents doc_type='resume'）；返回 (text, title)。"""
    try:
        db = _db()
        with db.get_conn() as conn:
            if resume_id:
                row = conn.execute(
                    """SELECT id, title, metadata FROM documents
                       WHERE id = ? AND doc_type = 'resume'
                         AND json_extract(metadata, '$.user_id') = ?""",
                    (resume_id, user_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """SELECT id, title, metadata FROM documents
                       WHERE doc_type = 'resume'
                         AND json_extract(metadata, '$.user_id') = ?
                       ORDER BY created_at DESC LIMIT 1""",
                    (user_id,),
                ).fetchone()
    except Exception as e:
        logger.error("score: attachment resume load failed: %s", e)
        return "", "附件简历"
    if not row:
        return "", "附件简历"
    meta = json.loads(row["metadata"] or "{}")
    text = str(meta.get("markdown") or "")
    if not text.strip():
        extracted = meta.get("extracted") or {}
        parts = [str(extracted.get("summary") or "")]
        for exp in (extracted.get("experiences") or [])[:10]:
            parts.append(" ".join(str(v) for v in (
                exp.get("company"), exp.get("title"), exp.get("description")) if v))
        text = "\n".join(p for p in parts if p.strip())
    return text[:8000], str(row["title"] or "附件简历")


def _heuristic_score(text: str) -> dict:
    """无 LLM 时的启发式评分（完整度驱动，分数区间保守）。"""
    has_name = "姓名" in text or "基本信息" in text
    has_summary = "自我评价" in text
    has_work = "工作经历" in text or "项目经历" in text
    has_edu = "教育经历" in text or "学历" in text
    has_cert = "证书" in text
    length = len(text.strip())

    completeness = 20 + (15 if has_name else 0) + (15 if has_summary else 0) \
        + (15 if has_work else 0) + (10 if has_edu else 0) + (5 if has_cert else 0)
    richness = min(20, length // 60)
    clarity = min(15, max(5, length // 120))
    overall = max(40, min(88, int(completeness * 0.6 + richness + clarity)))

    suggestions: list[str] = []
    if not has_summary:
        suggestions.append("补充自我评价，突出核心竞争力与职业目标")
    if not has_work:
        suggestions.append("补充工作/项目经历，用量化成果描述职责")
    if not has_edu:
        suggestions.append("补充教育经历（学校/学历/专业/时间）")
    if length < 300:
        suggestions.append("扩充简历内容，建议控制在 300 字以上")
    if not suggestions:
        suggestions.append("简历结构完整，可进一步用量化数据强化成果表述")

    return {
        "score": overall,
        "dimensions": [
            {"name": "完整度", "score": min(100, completeness), "comment": "基本信息与各板块覆盖情况"},
            {"name": "内容丰富度", "score": min(100, richness * 5), "comment": f"简历文本约 {length} 字"},
            {"name": "经历匹配", "score": 85 if has_work else 50, "comment": "工作/项目经历描述情况"},
            {"name": "表述清晰度", "score": min(100, clarity * 6), "comment": "段落结构与表达质量"},
        ],
        "suggestions": suggestions,
        "summary": f"综合评分 {overall} 分，" + ("结构较为完整，可按建议继续打磨。" if overall >= 70
                                                 else "建议按优化建议补充关键板块。"),
    }


def _llm_score(text: str) -> dict | None:
    """LLM 评分（best-effort，失败/超时返回 None 走启发式）。"""
    try:
        from src.agents.central_brain import _call_llm

        prompt = (
            "你是一位资深HR。请对以下简历打分。输出 JSON（不要其他文字）：\n"
            "{\n"
            '  "score": 数字(0-100),\n'
            '  "dimensions": [{"name": "维度名", "score": 数字(0-100), "comment": "一句话点评"}],\n'
            '  "suggestions": ["建议1", "建议2"],\n'
            '  "summary": "综合评语"\n'
            "}\n"
            "维度须覆盖：完整度、内容丰富度、经历匹配、表述清晰度。\n\n"
            f"简历内容：\n{text[:6000]}"
        )
        response = _call_llm(prompt)
        if not response:
            return None
        import re as _re
        raw = response.strip()
        if "```" in raw:
            m = _re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
            if m:
                raw = m.group(1).strip()
        data = json.loads(raw)
        score = int(data.get("score") or 0)
        if score <= 0:
            return None
        dims = []
        for d in (data.get("dimensions") or [])[:8]:
            if isinstance(d, dict) and d.get("name"):
                dims.append({
                    "name": str(d["name"])[:20],
                    "score": max(0, min(100, int(d.get("score") or 0))),
                    "comment": str(d.get("comment") or "")[:120],
                })
        suggestions = [str(s)[:120] for s in (data.get("suggestions") or [])[:8] if s]
        return {
            "score": max(0, min(100, score)),
            "dimensions": dims,
            "suggestions": suggestions,
            "summary": str(data.get("summary") or "")[:300],
        }
    except Exception as e:
        logger.warning("score LLM failed, fallback to heuristic: %s", e)
        return None


@online_resume_bp.route("/score", methods=["POST"])
@require_auth
@require_consent("jobseeker_core")
def score_resume():
    """简历评分（T024）：source: online | attachment；空简历返回可识别错误。"""
    data = request.get_json(silent=True) or {}
    source = str(data.get("source") or "online").strip()
    resume_id = str(data.get("resume_id") or "").strip()

    if source not in ("online", "attachment"):
        return jsonify(error="bad_request", message="source 必须为 online 或 attachment"), 400

    user_id = str(g.user_id)
    if source == "online":
        text = _load_online_resume_text(user_id)
        title = "在线简历"
    else:
        text, title = _load_attachment_resume_text(user_id, resume_id)

    if not text.strip():
        return jsonify(error="empty_resume", message="简历内容为空，请先完善简历"), 422

    result = _llm_score(text)
    if result is None:
        result = _heuristic_score(text)

    # 服务记录（个人服务记录页数据源）
    try:
        db = _db()
        with db.get_conn() as conn:
            conn.execute(
                """INSERT INTO service_records (id, user_id, record_type, summary, ref_id)
                   VALUES (?, ?, 'score', ?, ?)""",
                (str(uuid.uuid4()), user_id, f"{title}评分 {result['score']}分", resume_id),
            )
    except Exception as e:
        logger.warning("score service record insert failed: %s", e)

    logger.info("resume scored user=%s source=%s score=%s", user_id, source, result["score"])
    return jsonify(
        score=result["score"],
        dimensions=result["dimensions"],
        suggestions=result["suggestions"],
        summary=result["summary"],
        source=source,
    )
