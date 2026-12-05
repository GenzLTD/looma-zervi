"""G-P1 derived profile: recompute a growth view from active timeline events.

The stored row is an explanation of which events counted and how they were
weighted. It is not a skill score and it does not infer motivation.
Deleted and superseded events are left out. The row is replaced on every read.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from src.timeline.events import hypothesis_weight_cap

PROFILE_VERSION = "derived_profile_v1"
_EVIDENCE_REF_LIMIT = 50

# signal_quality -> multiplier. Hypothesis does not use this table; it uses
# hypothesis_weight_cap so a starting guess cannot outweigh later evidence.
_QUALITY_WEIGHT = {
    "observed": 1.0,
    "self_report": 0.45,
    "external": 0.4,
}


def recompute_derived_profile(db, user_id: str) -> dict[str, Any]:
    """Load countable events, upsert derived_profiles, return the growth view."""
    events = _load_countable_events(db, user_id)
    active_months = _active_months(events)
    hyp_cap = hypothesis_weight_cap(active_months or 0.5)
    weighted = [_annotate(event, hyp_cap) for event in events]

    by_kind: dict[str, float] = {}
    by_month: dict[str, dict[str, float]] = {}
    for item in weighted:
        kind = item["event_kind"]
        by_kind[kind] = round(by_kind.get(kind, 0.0) + item["weight"], 4)
        month = item["month"]
        if not month:
            continue
        bucket = by_month.setdefault(month, {"event_count": 0, "weight": 0.0})
        bucket["event_count"] += 1
        bucket["weight"] = round(bucket["weight"] + item["weight"], 4)

    n = len(weighted)
    evidence_n = sum(1 for item in weighted if item["weight_role"] == "evidence")
    kinds = {item["event_kind"] for item in weighted}
    confidence, message = _confidence_band(n)
    skill_vector = {
        "note": "按事件类型汇总的证据权重，不是技能评分",
        "by_event_kind": by_kind,
    }
    growth_curve = [
        {"month": month, "event_count": int(bucket["event_count"]), "weight": bucket["weight"]}
        for month, bucket in sorted(by_month.items())
    ]
    motivation = {
        "status": "not_inferred",
        "note": "派生层不从事件猜测动机",
    }
    evidence_refs = [
        {
            "id": item["id"],
            "event_kind": item["event_kind"],
            "signal_quality": item["signal_quality"],
            "weight_role": item["weight_role"],
            "confidence": item["confidence"],
            "weight": item["weight"],
        }
        for item in weighted[:_EVIDENCE_REF_LIMIT]
    ]
    computed_at = datetime.now().isoformat(timespec="seconds")
    _upsert_profile(
        db,
        user_id,
        skill_vector=skill_vector,
        growth_curve=growth_curve,
        motivation=motivation,
        data_density=float(n),
        confidence_overall=confidence,
        hypothesis_weight=hyp_cap,
        computed_at=computed_at,
    )
    return {
        "confidence": confidence,
        "message": message,
        "event_count": n,
        "hypothesis_present": "initial_hypothesis" in kinds,
        "hypothesis_weight_cap": hyp_cap,
        "hypothesis_weight": hyp_cap,
        "data_density": n,
        "dimensions": _dimensions(evidence_n, len(kinds), weighted),
        "evidence_refs": evidence_refs,
        "skill_vector": skill_vector,
        "growth_curve": growth_curve,
        "motivation_pattern": motivation,
        "computed_at": computed_at,
        "version": PROFILE_VERSION,
    }


def _load_countable_events(db, user_id: str) -> list[dict]:
    """Active rows only. Deleted and superseded events do not count."""
    with db.get_conn() as conn:
        rows = conn.execute(
            """SELECT id, event_kind, occurred_at, signal_quality, confidence,
                      weight_role, status, superseded_by
               FROM timeline_events
               WHERE user_id = ?
                 AND status = 'active'
                 AND (superseded_by IS NULL OR superseded_by = '')
               ORDER BY occurred_at ASC, recorded_at ASC""",
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _annotate(event: dict, hyp_cap: float) -> dict[str, Any]:
    quality = str(event.get("signal_quality") or "")
    role = str(event.get("weight_role") or "")
    try:
        confidence = float(event.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0.0
    if quality == "hypothesis" or role == "hypothesis":
        weight = round(confidence * hyp_cap, 4)
    else:
        weight = round(_QUALITY_WEIGHT.get(quality, 0.5) * confidence, 4)
    occurred = str(event.get("occurred_at") or "")
    return {
        "id": event.get("id"),
        "event_kind": str(event.get("event_kind") or ""),
        "signal_quality": quality,
        "weight_role": role,
        "confidence": confidence,
        "weight": weight,
        "month": occurred[:7] if len(occurred) >= 7 else "",
    }


def _active_months(events: list[dict]) -> float:
    months = set()
    for event in events:
        ts = str(event.get("occurred_at") or "")[:7]
        if len(ts) == 7:
            months.add(ts)
    return float(len(months))


def _confidence_band(n: int) -> tuple[str, str]:
    if n < 3:
        return (
            "low",
            "职业画像正在建立。先完成本周记录或添加一个项目，"
            "画像会随着实际经历逐渐准确。",
        )
    if n < 8:
        return (
            "medium",
            "你的职业画像正在完善中。初步判断已建立。"
            "继续记录实际行动和项目经历，可以进一步完善职业画像。",
        )
    return (
        "building",
        "职业画像已有较完整的行为记录。"
        "持续记录每周行动和项目，画像会继续调整。",
    )


def _dimensions(evidence_n: int, kind_n: int, weighted: list[dict]) -> list[dict]:
    expression_n = sum(
        1
        for item in weighted
        if item["event_kind"] in ("project_record", "interaction_log", "check_in")
    )
    return [
        {
            "id": "action_density",
            "label": "行动密度",
            "level": min(5, evidence_n),
            "max": 5,
            "hint": "计入的有效行为条数，满分 5。已删除和已修正的事件不计。",
        },
        {
            "id": "exploration",
            "label": "探索广度",
            "level": min(5, kind_n),
            "max": 5,
            "hint": "计入的记录类型数，满分 5",
        },
        {
            "id": "expression",
            "label": "表达沉淀",
            "level": min(5, expression_n),
            "max": 5,
            "hint": "签到、项目、对话等主动记录，满分 5",
        },
    ]


def _upsert_profile(
    db,
    user_id: str,
    *,
    skill_vector: dict,
    growth_curve: list,
    motivation: dict,
    data_density: float,
    confidence_overall: str,
    hypothesis_weight: float,
    computed_at: str,
) -> None:
    with db.get_conn() as conn:
        conn.execute(
            """INSERT INTO derived_profiles (
                   user_id, skill_vector_json, growth_curve_json,
                   motivation_pattern_json, data_density, confidence_overall,
                   hypothesis_weight, computed_at, version
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                   skill_vector_json = excluded.skill_vector_json,
                   growth_curve_json = excluded.growth_curve_json,
                   motivation_pattern_json = excluded.motivation_pattern_json,
                   data_density = excluded.data_density,
                   confidence_overall = excluded.confidence_overall,
                   hypothesis_weight = excluded.hypothesis_weight,
                   computed_at = excluded.computed_at,
                   version = excluded.version""",
            (
                user_id,
                json.dumps(skill_vector, ensure_ascii=False),
                json.dumps(growth_curve, ensure_ascii=False),
                json.dumps(motivation, ensure_ascii=False),
                data_density,
                confidence_overall,
                hypothesis_weight,
                computed_at,
                PROFILE_VERSION,
            ),
        )
