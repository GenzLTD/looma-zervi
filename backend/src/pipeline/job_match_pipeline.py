"""
Job Match Pipeline — Match resumes to job listings with multi-dimension LLM scoring.

Migrated from Tatha's scoring engine.  Uses _call_llm() with structured prompts
for 11-dimension scoring (钱多事少离家近 + 技能/经验/职级/公司吸引力等).
"""
from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger("looma.job_match")


def _score_resume_vs_job(resume_text: str, job_info: dict) -> dict:
    """Score one resume against one job description via LLM.

    Returns a dict with multi-dimension scores matching Tatha's JobMatchScore schema.
    """
    from src.agents.central_brain import _call_llm

    title = job_info.get("title", "")
    company = job_info.get("company", "")
    location = job_info.get("location", "")
    description = job_info.get("description", "") or f"{title} @ {company}"
    salary_range = job_info.get("salary_range", "")

    # Build rich job description for scoring
    jd_parts = [description]
    if location:
        jd_parts.insert(0, f"工作地点：{location}")
    if salary_range:
        jd_parts.insert(0, f"薪资范围：{salary_range}")
    if company:
        jd_parts.insert(0, f"公司：{company}")
    if title:
        jd_parts.insert(0, f"职位：{title}")

    jd_text = "\n".join(jd_parts)

    prompt = (
        "你是职业成长合伙人 Tatha 引擎，请分析「简历」与「职位描述」的匹配度。"
        "只输出结构化 JSON，不要任何解释或前缀。\n\n"
        "维度与范围：\n"
        "- background_match: 领域/背景匹配 0–10\n"
        "- skills_overlap: 技能重叠 0–30\n"
        "- experience_relevance: 经历相关性 0–30\n"
        "- seniority: 职级匹配 0–10\n"
        "- language_requirement: 语言要求匹配 0–10\n"
        "- company_score: 公司/岗位吸引力 0–10\n"
        "- salary_match: 薪资匹配 0–10，未提及则 5\n"
        "- location_match: 地点匹配 0–10，未提及则 5\n"
        "- culture_workload_match: 文化/强度匹配 0–10，未提及则 5\n"
        "- overall: 综合分 0–100，为各项加权综合\n"
        "- summary: 一句话匹配摘要（30字以内）\n"
        "- keywords: 已匹配技能/关键词列表（3-8个）\n"
        "- fit_bullets: 匹配要点列表（3-5条，每条15字以内）\n"
        "- missing_skills: 缺失或偏弱的关键技能名称列表（0-6个）\n"
        "- gap_analysis: 技能差距分析数组（0-5项），每项含 "
        "skill / current_level / required_level / gap / suggestion / "
        "estimated_effort / priority(high|medium|low)\n"
        "- improvement_plan: 必填。针对该职位的个性化提升计划 Markdown 短文"
        "（至少 3 条可执行步骤，结合 gap_analysis；禁止空字符串）\n\n"
        "输出格式：\n"
        "{\n"
        '  "overall": 85,\n'
        '  "background_match": 8,\n'
        '  "skills_overlap": 25,\n'
        '  "experience_relevance": 25,\n'
        '  "seniority": 8,\n'
        '  "language_requirement": 8,\n'
        '  "company_score": 7,\n'
        '  "salary_match": 6,\n'
        '  "location_match": 7,\n'
        '  "culture_workload_match": 5,\n'
        '  "summary": "技能高度匹配，地点便利，薪资有竞争力",\n'
        '  "keywords": ["Python", "FastAPI", "NLP"],\n'
        '  "fit_bullets": ["技能高度重叠", "行业背景匹配", "地点便利"],\n'
        '  "missing_skills": ["分布式事务", "系统设计"],\n'
        '  "gap_analysis": [\n'
        '    {"skill":"分布式事务","current_level":"了解概念",'
        '"required_level":"能独立设计方案","gap":"缺少生产实战",'
        '"suggestion":"学习2PC/TCC/Saga并完成Demo",'
        '"estimated_effort":"2-4周","priority":"high"}\n'
        "  ],\n"
        '  "improvement_plan": "### 提升路径\\n'
        '1. **分布式事务**（高优先，2-4周）：完成 TCC/Saga Demo 并写入简历\\n'
        '2. **系统设计**（中优先）：补齐高并发案例\\n'
        '3. **作品沉淀**：用项目量化成果准备面试故事"\n'
        "}\n\n"
        "重要：JSON 必须包含非空的 improvement_plan 字段。\n\n"
        f"【简历内容】\n{resume_text[:4000]}\n\n"
        f"【职位描述】\n{jd_text[:4000]}\n\n"
        "请输出完整 JSON（含 improvement_plan）："
    )

    try:
        response = _call_llm(prompt)
    except Exception as e:
        logger.warning(f"LLM call failed for job scoring: {e}")
        return _default_score()

    if not response:
        return _default_score()

    resp = response.strip()
    if "```" in resp:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", resp)
        if m:
            resp = m.group(1).strip()

    try:
        scores = json.loads(resp)
        return _sanitize_scores(scores)
    except json.JSONDecodeError:
        logger.warning("LLM returned non-JSON for job scoring, using defaults")
        return _default_score()


def _sanitize_gap_item(item: object) -> dict | None:
    """Normalize one gap_analysis entry; drop invalid objects."""
    if not isinstance(item, dict):
        return None
    skill = str(item.get("skill") or "").strip()
    if not skill:
        return None
    priority = str(item.get("priority") or "medium").lower()
    if priority not in ("high", "medium", "low"):
        priority = "medium"
    return {
        "skill": skill,
        "current_level": str(item.get("current_level") or "").strip(),
        "required_level": str(item.get("required_level") or "").strip(),
        "gap": str(item.get("gap") or "").strip(),
        "suggestion": str(item.get("suggestion") or "").strip(),
        "estimated_effort": str(item.get("estimated_effort") or "").strip(),
        "priority": priority,
    }


_PRIORITY_LABEL = {"high": "高", "medium": "中", "low": "低"}


def _derive_improvement_plan(
    gap_analysis: list[dict],
    missing_skills: list[str],
    summary: str,
) -> str:
    """Build a Markdown plan when LLM omits or truncates improvement_plan."""
    lines = ["### 提升路径"]
    if summary:
        lines.append(f"> {summary}")
        lines.append("")

    ordered = sorted(
        gap_analysis,
        key=lambda g: {"high": 0, "medium": 1, "low": 2}.get(g.get("priority", "medium"), 1),
    )
    if ordered:
        for i, g in enumerate(ordered[:5], 1):
            skill = g.get("skill") or "关键能力"
            pri = _PRIORITY_LABEL.get(g.get("priority", "medium"), "中")
            effort = g.get("estimated_effort") or "按周推进"
            suggestion = g.get("suggestion") or g.get("gap") or "针对岗位要求补齐实践与作品"
            lines.append(f"{i}. **{skill}**（优先：{pri}，周期：{effort}）：{suggestion}")
    elif missing_skills:
        for i, skill in enumerate(missing_skills[:5], 1):
            lines.append(f"{i}. **{skill}**：对照 JD 补齐学习路径，并形成可展示的项目/案例。")
    else:
        lines.append("1. 对照职位要求梳理技能差距，优先补齐核心硬技能。")
        lines.append("2. 用 1–2 个可量化项目沉淀作品，写入简历与面试故事。")
        lines.append("3. 针对目标公司准备岗位相关问题与案例表达。")

    lines.append("")
    lines.append("完成上述步骤后，可再次匹配该职位以复查提升效果。")
    return "\n".join(lines).strip()[:2000]


def _sanitize_scores(raw: dict) -> dict:
    """Clamp all score fields to valid ranges and fill in defaults."""
    def _clamp(val, lo, hi, default=None):
        try:
            v = int(float(val))
            return max(lo, min(hi, v))
        except (TypeError, ValueError):
            return default if default is not None else lo

    keywords = raw.get("keywords") if isinstance(raw.get("keywords"), list) else []
    fit_bullets = raw.get("fit_bullets") if isinstance(raw.get("fit_bullets"), list) else []
    missing_skills = (
        raw.get("missing_skills") if isinstance(raw.get("missing_skills"), list) else []
    )
    missing_skills = [str(s).strip() for s in missing_skills if str(s).strip()][:6]

    gap_raw = raw.get("gap_analysis") if isinstance(raw.get("gap_analysis"), list) else []
    gap_analysis = []
    for item in gap_raw[:5]:
        cleaned = _sanitize_gap_item(item)
        if cleaned:
            gap_analysis.append(cleaned)

    # Derive missing_skills from gap_analysis when LLM omitted the list
    if not missing_skills and gap_analysis:
        missing_skills = [g["skill"] for g in gap_analysis]

    summary = raw.get("summary", "") if isinstance(raw.get("summary"), str) else ""

    improvement_plan = raw.get("improvement_plan")
    if not isinstance(improvement_plan, str):
        improvement_plan = ""
    improvement_plan = improvement_plan.strip()
    if not improvement_plan:
        improvement_plan = _derive_improvement_plan(gap_analysis, missing_skills, summary)

    return {
        "overall":                _clamp(raw.get("overall"), 0, 100, 50),
        "background_match":        _clamp(raw.get("background_match"), 0, 10, 5),
        "skills_overlap":          _clamp(raw.get("skills_overlap"), 0, 30, 15),
        "experience_relevance":    _clamp(raw.get("experience_relevance"), 0, 30, 15),
        "seniority":               _clamp(raw.get("seniority"), 0, 10, 5),
        "language_requirement":    _clamp(raw.get("language_requirement"), 0, 10, 5),
        "company_score":           _clamp(raw.get("company_score"), 0, 10, 5),
        "salary_match":            _clamp(raw.get("salary_match"), 0, 10, 5),
        "location_match":          _clamp(raw.get("location_match"), 0, 10, 5),
        "culture_workload_match":  _clamp(raw.get("culture_workload_match"), 0, 10, 5),
        "summary":                 summary,
        "keywords":                [str(k) for k in keywords if str(k).strip()][:8],
        "fit_bullets":             [str(b) for b in fit_bullets if str(b).strip()][:5],
        "missing_skills":          missing_skills,
        "gap_analysis":            gap_analysis,
        "improvement_plan":        improvement_plan[:2000],
    }


# 九项满分合计 130。综合分 0–100 = round(100 * 九项之和 / 130)。
_DIM_MAX: tuple[tuple[str, int], ...] = (
    ("background_match", 10),
    ("skills_overlap", 30),
    ("experience_relevance", 30),
    ("seniority", 10),
    ("language_requirement", 10),
    ("company_score", 10),
    ("salary_match", 10),
    ("location_match", 10),
    ("culture_workload_match", 10),
)
_DIM_SUM = sum(mx for _, mx in _DIM_MAX)
_EXP_GAP_RE = re.compile(r"经验|实施|项目|经历|年限|部署")
_DOMAIN_RE = re.compile(r"政务|行业|领域|专业背景")
_COMM_POS_RE = re.compile(r"沟通|文档|表达|写作|语言")
_COMM_OK_RE = re.compile(r"尚可|较强|良好|熟练|不错|匹配|较好")
_COMM_BAD_RE = re.compile(r"沟通不足|表达不足|文档能力不足|语言不足|缺沟通")


def _placeholder_dimensions() -> dict[str, int]:
    return {key: mx // 2 for key, mx in _DIM_MAX}


def dimensions_are_placeholder(scores: dict | None) -> bool:
    """九项都停在中位分时，不是综合分的分解。"""
    if not isinstance(scores, dict):
        return False
    for key, mid in _placeholder_dimensions().items():
        try:
            val = int(float(scores.get(key)))
        except (TypeError, ValueError):
            return False
        if val != mid:
            return False
    return True


def _overall_point_target(overall: int) -> int:
    """与前端同一套半入整数：避免 Python round 的银行家舍入。"""
    return (max(0, min(100, overall)) * _DIM_SUM + 50) // 100


def _fit_points(raw: list[float], maxima: list[int], target: int) -> list[int]:
    """把一组正数收成整数，各项不超过满分，总和等于 target。"""
    n = len(raw)
    if target <= 0 or n == 0:
        return [0] * n
    total = sum(raw)
    scaled = [p * target / total for p in raw] if total > 0 else [target * mx / _DIM_SUM for mx in maxima]
    floors = [min(mx, int(p)) for p, mx in zip(scaled, maxima)]
    leftover = target - sum(floors)
    order = sorted(
        range(n),
        key=lambda i: (scaled[i] - floors[i], maxima[i]),
        reverse=True,
    )
    guard = 0
    while leftover > 0 and guard < 400:
        guard += 1
        moved = False
        for i in order:
            if floors[i] < maxima[i]:
                floors[i] += 1
                leftover -= 1
                moved = True
                if leftover == 0:
                    break
        if not moved:
            break
    while leftover < 0 and guard < 800:
        guard += 1
        i = max(range(n), key=lambda j: floors[j])
        if floors[i] <= 0:
            break
        floors[i] -= 1
        leftover += 1
    return floors


def _proportional_dimensions(overall: int) -> dict[str, int]:
    target = _overall_point_target(overall)
    raw = [overall / 100 * mx for _, mx in _DIM_MAX]
    fitted = _fit_points(raw, [mx for _, mx in _DIM_MAX], target)
    return {key: val for (key, _), val in zip(_DIM_MAX, fitted)}


def fit_dimensions_to_overall(scores: dict, overall: int) -> dict[str, int]:
    """保留各项相对高低，把九项之和收到与综合分一致。"""
    overall = max(0, min(100, int(overall)))
    raw = []
    maxima = []
    for key, mx in _DIM_MAX:
        try:
            val = float(scores.get(key) or 0)
        except (TypeError, ValueError):
            val = 0
        raw.append(max(0.0, min(float(mx), val)))
        maxima.append(mx)
    fitted = _fit_points(raw, maxima, _overall_point_target(overall))
    return {key: val for (key, _), val in zip(_DIM_MAX, fitted)}


def allocate_dimension_scores(
    overall: int,
    *,
    gaps: list | None = None,
    missing: list | None = None,
    matched: list | None = None,
    summary: str = "",
    fit_notes: str = "",
) -> dict[str, int]:
    """没有模型分项时，按综合分铺开九项，再用差距和匹配依据挪分。

    薪资、地点等正文没提到的项保持综合分的同一比例。
    经历、技能、背景上的差距从这些项挪到有正面依据的项（如沟通）。
    挪完后九项之和仍等于综合分对应的满分权重。
    """
    try:
        overall_i = int(float(overall))
    except (TypeError, ValueError):
        overall_i = 0
    overall_i = max(0, min(100, overall_i))
    dims = _proportional_dimensions(overall_i)
    if overall_i <= 0:
        return dims

    gap_rows = [g for g in (gaps or []) if isinstance(g, dict)]
    missing_skills = [str(s).strip() for s in (missing or []) if str(s).strip()]
    matched_skills = [str(s).strip() for s in (matched or []) if str(s).strip()]
    text = " ".join(
        [
            summary or "",
            fit_notes or "",
            " ".join(missing_skills),
            " ".join(
                f"{g.get('skill', '')} {g.get('gap', '')} {g.get('current_level', '')}"
                for g in gap_rows
            ),
        ]
    )

    exp_pts = 0
    for g in gap_rows:
        blob = f"{g.get('skill', '')} {g.get('gap', '')} {g.get('current_level', '')}"
        if not _EXP_GAP_RE.search(blob):
            continue
        priority = str(g.get("priority") or "medium")
        exp_pts += 2 if priority == "high" else 1 if priority == "medium" else 0
    skill_pts = max(0, len(missing_skills) - len(matched_skills))
    bg_pts = 1 if _DOMAIN_RE.search(text) else 0
    lang_room = 0
    if _COMM_POS_RE.search(text) and _COMM_OK_RE.search(text) and not _COMM_BAD_RE.search(text):
        lang_room = 4 if re.search(r"尚可|较强|良好|较好", text) else 2
    lang_room = min(lang_room, 10 - dims["language_requirement"])

    donors = [
        ("experience_relevance", exp_pts),
        ("skills_overlap", skill_pts),
        ("background_match", bg_pts),
    ]
    budget = min(sum(pts for _, pts in donors), lang_room)
    for key, pts in donors:
        if budget <= 0 or pts <= 0:
            continue
        floor = max(0, dims[key] // 3)
        room = max(0, dims[key] - floor)
        move = min(pts, room, budget)
        dims[key] -= move
        dims["language_requirement"] += move
        budget -= move
    return dims


def _default_score() -> dict:
    """Fallback score when LLM fails."""
    summary = "AI 评分暂不可用"
    return {
        "overall": 50,
        "background_match": 5,
        "skills_overlap": 15,
        "experience_relevance": 15,
        "seniority": 5,
        "language_requirement": 5,
        "company_score": 5,
        "salary_match": 5,
        "location_match": 5,
        "culture_workload_match": 5,
        "summary": summary,
        "keywords": [],
        "fit_bullets": [],
        "missing_skills": [],
        "gap_analysis": [],
        "improvement_plan": _derive_improvement_plan([], [], summary),
    }


def word_overlap_score(resume_text: str, job_desc: str) -> int:
    """Simple keyword overlap score (0-100), used only as tiebreaker."""
    if not job_desc:
        return 0
    resume_words = set(resume_text.lower().split())
    job_words = set(job_desc.lower().split())
    if not job_words:
        return 0
    overlap = len(resume_words & job_words)
    ratio = min(1.0, overlap / len(job_words))
    return int(ratio * 100)


def run_job_match_pipeline(
    resume_text: str,
    jobs: list[dict] | None = None,
) -> tuple[list[dict], int]:
    """Score a resume against each job, sort by overall score, return top matches.

    Args:
        resume_text: Full resume content for matching
        jobs:        List of job dicts (id, title, company, location, salary_range, description).
                     If None, uses MOCK_JOPS from the old pipeline.

    Returns:
        (matches list, total evaluated count)
    """
    resume_text = (resume_text or "").strip()
    if not resume_text:
        return [], 0

    if jobs is None:
        from src.api.routes.jobs_routes import MOCK_JOBS
        jobs = MOCK_JOBS

    if not jobs:
        return [], 0

    results = []
    for job in jobs:
        score = _score_resume_vs_job(resume_text, job)

        # Build the match result combining job info + scores + derived display fields
        jd_text = str(job.get("description") or "")[:4000]
        match = {
            "job_id": job.get("id", ""),
            "title": job.get("title", ""),
            "company": job.get("company", ""),
            "location": job.get("location", ""),
            "salary_range": job.get("salary_range", ""),
            "description": jd_text,
            "jd_snapshot": jd_text,
            # Multi-dimension scores (from Tatha's model)
            "scores": score,
            # Legacy display fields (backward compatible with frontend)
            "reason": score.get("summary", ""),
            "matched_skills": score.get("keywords", []),
            "missing_skills": score.get("missing_skills", []),
            "fit_bullets": score.get("fit_bullets", []),
            "gap_analysis": score.get("gap_analysis", []),
            "improvement_plan": score.get("improvement_plan", ""),
        }
        results.append(match)

    # Sort by overall score descending
    results.sort(key=lambda m: m["scores"]["overall"], reverse=True)
    return results, len(results)


# ── Fair match funnel（招聘会撮合推荐，contracts/jobs/fair_match.v1.json）──
#
# 旧全库模式的问题：run_job_match_pipeline 对每岗调一次 _score_resume_vs_job
# （串行 LLM），池内 3418 岗 = 3418 次调用（单岗实测 2.8s，全库 ≈2.7 小时），
# 契约 safety 条款禁止。撮合漏斗：
#   L0 硬过滤（零 LLM）：city / attendance；
#   L1 预排（零 LLM）：标题+描述 词面/bigram 重叠 → top pre_ranked；
#   L2 LLM 精评：仅 top-K（紧凑 schema，批量 prompt，并发 worker）；
#   L3 排序：overall 降序取 Top-N → gap 补全（enrich，一次 LLM）。
# rank 由路由层在 jobfair 重排后赋值（1..N 连续）。

FAIR_PRE_RANKED_MAX = 200    # 契约 caps.pre_ranked_max
FAIR_LLM_TOP_K = 32          # L2 精评窗口（契约 cap 60 内取 32 控时延）
FAIR_LLM_BATCH_SIZE = 8      # 每次 LLM 批量打分岗位数
FAIR_LLM_MAX_WORKERS = 4     # 批量打分并发度

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[a-z0-9+#.]{2,}")


def _tokenize_zh_en(text: str) -> set[str]:
    """中英混合分词：CJK 二元组 + 拉丁词（whitespace split 对中文无效，L1 需要）。"""
    text = (text or "").lower()
    tokens = {w for w in _LATIN_RE.findall(text)}
    cjk = _CJK_RE.findall(text)
    for a, b in zip(cjk, cjk[1:]):
        tokens.add(a + b)
    return tokens


def _strlist(raw: object, cap: int) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()][:cap]


def hard_filter_jobs(jobs: list[dict], city: str = "", attendance: str = "") -> list[dict]:
    """L0 硬过滤（零 LLM）。

    city:       job.location 包含匹配（不区分大小写）；空 = 不过滤。
    attendance: 仅 'online_offline' | 'online_only' 生效，要求 job 已带
                attendance 字段（路由层经 companies 表富化）；其余值不过滤。
    """
    city = (city or "").strip()
    attendance = (attendance or "").strip()
    if not city and attendance not in ("online_offline", "online_only"):
        return list(jobs)
    out: list[dict] = []
    for job in jobs:
        if city:
            loc = str(job.get("location") or "").lower()
            if city.lower() not in loc:
                continue
        if attendance in ("online_offline", "online_only"):
            if (job.get("attendance") or "") != attendance:
                continue
        out.append(job)
    return out


def _pre_rank_score(resume_tokens: set[str], job: dict) -> float:
    """L1 词面分：标题命中权重 60、描述命中权重 40（0..100 量纲）。"""
    title_tokens = _tokenize_zh_en(str(job.get("title") or ""))
    desc_tokens = _tokenize_zh_en(str(job.get("description") or "")[:2000])
    title_hit = (
        len(title_tokens & resume_tokens) / len(title_tokens) if title_tokens else 0.0
    )
    desc_hit = len(desc_tokens & resume_tokens) / len(desc_tokens) if desc_tokens else 0.0
    return title_hit * 60.0 + desc_hit * 40.0


def pre_rank_jobs(
    resume_text: str,
    jobs: list[dict],
    limit: int = FAIR_PRE_RANKED_MAX,
) -> list[dict]:
    """L1 预排：词面重叠降序，稳定排序（同分保持 created_at 序），截断 limit。"""
    resume_tokens = _tokenize_zh_en(resume_text)
    ranked = sorted(jobs, key=lambda j: -_pre_rank_score(resume_tokens, j))
    return ranked[: max(1, limit)]


def _sanitize_batch_score(raw: dict) -> dict:
    """L2 批量打分归一化。模型给了分项就按综合分对齐；没给就按摘要和差距拆开。"""

    def _clamp(val, lo, hi, default):
        try:
            return max(lo, min(hi, int(float(val))))
        except (TypeError, ValueError):
            return default

    summary = str(raw.get("summary") or "").strip()[:120]
    overall = _clamp(raw.get("overall"), 0, 100, 50)
    keywords = _strlist(raw.get("keywords"), 6)
    fit_bullets = _strlist(raw.get("fit_bullets"), 3)
    missing = _strlist(raw.get("missing_skills"), 4)
    provided = {key: _clamp(raw.get(key), 0, mx, mx // 2) for key, mx in _DIM_MAX if key in raw}
    if provided and not dimensions_are_placeholder({**_placeholder_dimensions(), **provided}):
        dims = fit_dimensions_to_overall({**_placeholder_dimensions(), **provided}, overall)
    else:
        dims = allocate_dimension_scores(
            overall,
            missing=missing,
            matched=keywords,
            summary=summary,
            fit_notes=" ".join(fit_bullets),
        )
    return {
        "overall": overall,
        **dims,
        "summary": summary,
        "keywords": keywords,
        "fit_bullets": fit_bullets,
        "missing_skills": missing,
        "gap_analysis": [],
        "improvement_plan": "",
    }


def _score_resume_vs_jobs_batch(resume_text: str, jobs: list[dict]) -> list[dict]:
    """一次 LLM 调用对一批岗位打分（紧凑 schema），失败整批回退默认分。"""
    if not jobs:
        return []
    from src.agents.central_brain import _call_llm

    blocks = []
    for i, job in enumerate(jobs, 1):
        desc = str(job.get("description") or "")[:600]
        if not desc:
            desc = f"{job.get('title', '')} @ {job.get('company', '')}"
        parts = [f"### 岗位{i}", f"职位：{job.get('title', '')}", f"公司：{job.get('company', '')}"]
        if job.get("location"):
            parts.append(f"地点：{job.get('location')}")
        if job.get("salary_range"):
            parts.append(f"薪资：{job.get('salary_range')}")
        parts.append(f"描述：{desc}")
        blocks.append("\n".join(parts))

    prompt = (
        "你是职业成长合伙人 Tatha 引擎，请分析「简历」与下列每个「岗位」的匹配度。"
        "只输出一个 JSON 数组（不要解释、不要代码块），数组长度必须等于岗位数量，"
        "元素顺序与岗位一一对应。每个元素格式：\n"
        '{"overall": 0到100的整数, '
        '"background_match": 0到10, "skills_overlap": 0到30, "experience_relevance": 0到30, '
        '"seniority": 0到10, "language_requirement": 0到10, "company_score": 0到10, '
        '"salary_match": 0到10, "location_match": 0到10, "culture_workload_match": 0到10, '
        '"summary": "25字以内匹配摘要", '
        '"keywords": ["已匹配技能关键词，2-4个"], "fit_bullets": ["匹配要点，2-3条，每条12字以内"], '
        '"missing_skills": ["缺失或偏弱的关键技能，0-4个"]}\n'
        "九项必须分开打，禁止全部填中位分。"
        "overall 必须等于 round(100 * 九项之和 / 130)。"
        "正文没写到的薪资、地点、公司、强度取该项满分的 overall%。\n\n"
        f"【简历内容】\n{resume_text[:3000]}\n\n" + "\n\n".join(blocks) +
        f"\n\n请输出包含 {len(jobs)} 个元素的 JSON 数组："
    )

    try:
        resp = (_call_llm(prompt) or "").strip()
    except Exception as e:
        logger.warning("fair batch LLM failed (%s jobs): %s", len(jobs), e)
        return [_default_score() for _ in jobs]
    if not resp:
        return [_default_score() for _ in jobs]
    if "```" in resp:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", resp)
        if m:
            resp = m.group(1).strip()
    try:
        arr = json.loads(resp)
    except json.JSONDecodeError:
        logger.warning("fair batch LLM non-JSON (%s jobs), using defaults", len(jobs))
        return [_default_score() for _ in jobs]
    if not isinstance(arr, list):
        return [_default_score() for _ in jobs]
    out = []
    for i in range(len(jobs)):
        raw = arr[i] if i < len(arr) and isinstance(arr[i], dict) else {}
        out.append(_sanitize_batch_score(raw))
    return out


def _score_jobs_concurrently(resume_text: str, top_jobs: list[dict]) -> list[dict]:
    """L2 并发批量打分：分批 + 线程池，保持输入顺序。

    _call_llm 依赖 Flask app context（llm_usage 审计读 current_app），
    worker 内逐个推 app context；批间互不共享连接，行为等同并发请求。
    """
    from concurrent.futures import ThreadPoolExecutor

    from flask import current_app

    if not top_jobs:
        return []
    app = current_app._get_current_object()
    batches = [
        top_jobs[i:i + FAIR_LLM_BATCH_SIZE]
        for i in range(0, len(top_jobs), FAIR_LLM_BATCH_SIZE)
    ]

    def _worker(batch: list[dict]) -> list[dict]:
        with app.app_context():
            return _score_resume_vs_jobs_batch(resume_text, batch)

    ordered: list[dict] = []
    with ThreadPoolExecutor(max_workers=FAIR_LLM_MAX_WORKERS) as pool:
        for scores in pool.map(_worker, batches):
            ordered.extend(scores)
    # 防御：批量结果数与输入对齐（单批失败已回退默认分，这里只做长度保险）
    while len(ordered) < len(top_jobs):
        ordered.append(_default_score())
    return ordered[: len(top_jobs)]


def enrich_gaps_batch(resume_text: str, matches: list[dict]) -> None:
    """L3 gap 补全：为最终 Top-N 就地补 gap_analysis / improvement_plan（一次 LLM）。

    失败或缺失时回退 _derive_improvement_plan 推导（非 LLM），保证契约必填的
    improvement_plan 非空。
    """
    if not matches:
        return
    from src.agents.central_brain import _call_llm

    blocks = []
    for i, m in enumerate(matches, 1):
        scores = m.get("scores") or {}
        missing = ", ".join(scores.get("missing_skills") or []) or "无"
        blocks.append(
            f"### 岗位{i}\n职位：{m.get('title', '')}\n公司：{m.get('company', '')}\n"
            f"匹配摘要：{scores.get('summary', '')}\n缺失技能：{missing}"
        )

    prompt = (
        "你是职业成长合伙人 Tatha 引擎。基于「简历」与下列岗位的匹配结论，"
        "为每个岗位输出技能差距分析。只输出一个 JSON 数组（不要解释、不要代码块），"
        "长度等于岗位数量，顺序一一对应。每个元素格式：\n"
        '{"gap_analysis": [{"skill": "技能名", "current_level": "当前水平", '
        '"required_level": "岗位要求水平", "gap": "差距描述", "suggestion": "补齐建议", '
        '"estimated_effort": "预计周期", "priority": "high|medium|low"}]}\n'
        "每岗 0-3 项，仅在确有差距时输出。\n\n"
        f"【简历内容】\n{resume_text[:2500]}\n\n" + "\n\n".join(blocks) +
        f"\n\n请输出包含 {len(matches)} 个元素的 JSON 数组："
    )

    arr: list | None = None
    try:
        resp = (_call_llm(prompt) or "").strip()
        if "```" in resp:
            mm = re.search(r"```(?:json)?\s*([\s\S]*?)```", resp)
            if mm:
                resp = mm.group(1).strip()
        parsed = json.loads(resp)
        if isinstance(parsed, list):
            arr = parsed
    except Exception as e:
        logger.warning("fair gap enrichment failed: %s", e)

    for i, m in enumerate(matches):
        scores = m.get("scores") or {}
        gap: list[dict] = []
        if arr and i < len(arr) and isinstance(arr[i], dict):
            for item in (arr[i].get("gap_analysis") or [])[:5]:
                cleaned = _sanitize_gap_item(item)
                if cleaned:
                    gap.append(cleaned)
        missing = list(scores.get("missing_skills") or [])
        if not missing and gap:
            missing = [g["skill"] for g in gap]
        summary = scores.get("summary") or ""
        plan = _derive_improvement_plan(gap, missing, summary)
        scores["gap_analysis"] = gap
        scores["missing_skills"] = missing
        scores["improvement_plan"] = plan
        if dimensions_are_placeholder(scores):
            scores.update(allocate_dimension_scores(
                int(scores.get("overall") or 0),
                gaps=gap,
                missing=missing,
                matched=scores.get("keywords") or [],
                summary=summary,
                fit_notes=" ".join(scores.get("fit_bullets") or []),
            ))
        m["gap_analysis"] = gap
        m["missing_skills"] = missing
        m["improvement_plan"] = plan


def run_fair_match_pipeline(
    resume_text: str,
    jobs: list[dict],
    *,
    top_n: int = 20,
    city: str = "",
    attendance: str = "",
) -> tuple[list[dict], dict]:
    """招聘会撮合漏斗（fair_match.v1.json）。

    Returns:
        (matches, funnel)：funnel = {hard_filtered, pre_ranked, llm_scored}，
        单调不增（hard_filtered ≥ pre_ranked ≥ llm_scored），契约判据。
    """
    resume_text = (resume_text or "").strip()
    try:
        top_n = max(1, min(int(top_n), 20))
    except (TypeError, ValueError):
        top_n = 20
    funnel = {"hard_filtered": 0, "pre_ranked": 0, "llm_scored": 0}
    if not resume_text or not jobs:
        return [], funnel

    # L0 硬过滤（零 LLM）
    pool = hard_filter_jobs(jobs, city=city, attendance=attendance)
    funnel["hard_filtered"] = len(pool)
    if not pool:
        return [], funnel

    # L1 预排（零 LLM）→ top pre_ranked
    ranked = pre_rank_jobs(resume_text, pool, FAIR_PRE_RANKED_MAX)
    funnel["pre_ranked"] = len(ranked)

    # L2 LLM 精评 top-K（批量 + 并发）
    top_k = ranked[:FAIR_LLM_TOP_K]
    funnel["llm_scored"] = len(top_k)
    scores_list = _score_jobs_concurrently(resume_text, top_k)

    # 组装（与 run_job_match_pipeline 同 item 形状，前端/报告复用）
    results: list[dict] = []
    for job, score in zip(top_k, scores_list):
        jd_text = str(job.get("description") or "")[:4000]
        results.append({
            "job_id": job.get("id", ""),
            "title": job.get("title", ""),
            "company": job.get("company", ""),
            "location": job.get("location", ""),
            "salary_range": job.get("salary_range", ""),
            "description": jd_text,
            "jd_snapshot": jd_text,
            "scores": score,
            "reason": score.get("summary", ""),
            "matched_skills": score.get("keywords", []),
            "missing_skills": score.get("missing_skills", []),
            "fit_bullets": score.get("fit_bullets", []),
            "gap_analysis": [],
            "improvement_plan": "",
        })

    # L3 排序取 Top-N → gap 补全（rank 由路由层在 jobfair 重排后赋 1..N）
    results.sort(key=lambda m: m["scores"]["overall"], reverse=True)
    matches = results[:top_n]
    enrich_gaps_batch(resume_text, matches)
    return matches, funnel
