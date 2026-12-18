"""POST /v1/mbti — 自述文本性格倾向，娱乐/参考，需单独同意 mbti_analyze。"""
from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from src.agents.mbti_analyzer import MIN_TEXT_LENGTH, MBTITextAnalyzer
from src.agents.mbti_career_match import get_career_match
from src.thomas_core.auth.decorators import require_auth
from src.thomas_core.compliance.consent import require_consent

logger = logging.getLogger("looma.mbti")
mbti_bp = Blueprint("mbti", __name__)


@mbti_bp.route("/mbti", methods=["POST"])
@require_auth
@require_consent("mbti_analyze")
def analyze_mbti():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    if len(text) < MIN_TEXT_LENGTH:
        return jsonify(
            error="bad_request",
            message=f"请至少写 {MIN_TEXT_LENGTH} 个字，描述做事风格或人际偏好。",
            status="insufficient",
        ), 400

    analyzer = MBTITextAnalyzer()
    analysis = analyzer.analyze_text(text)
    mbti_type = str(analysis.get("mbti_type") or "")
    career = get_career_match(mbti_type) if len(mbti_type) == 4 and "X" not in mbti_type else None
    status = "ok" if career else "partial"
    logger.info("mbti analyze type=%s status=%s", mbti_type, status)
    return jsonify(
        status=status,
        mbti_type=mbti_type,
        description=analysis.get("description") or "",
        confidence=analysis.get("confidence") or 0,
        dimensions=analysis.get("dimensions") or {},
        career_match=career,
        notice="结果仅供娱乐和自我参考，不是心理诊断。",
    )
