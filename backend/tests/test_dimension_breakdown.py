"""分项必须加总回综合分，不能再停在中位分。"""
from src.pipeline.job_match_pipeline import (
    _sanitize_batch_score,
    allocate_dimension_scores,
    dimensions_are_placeholder,
)

_DIM_MAX = {
    "background_match": 10,
    "skills_overlap": 30,
    "experience_relevance": 30,
    "seniority": 10,
    "language_requirement": 10,
    "company_score": 10,
    "salary_match": 10,
    "location_match": 10,
    "culture_workload_match": 10,
}


def _target(overall: int) -> int:
    return (overall * 130 + 50) // 100


def test_placeholder_midpoints_are_not_a_breakdown():
    neutral = {k: mx // 2 for k, mx in _DIM_MAX.items()}
    assert dimensions_are_placeholder(neutral)
    varied = dict(neutral)
    varied["background_match"] = 4
    assert not dimensions_are_placeholder(varied)


def test_no_evidence_stays_proportional_to_overall():
    dims = allocate_dimension_scores(30)
    assert sum(dims.values()) == _target(30)
    assert dims["skills_overlap"] == 9
    assert dims["experience_relevance"] == 9
    assert dims["salary_match"] == 3
    assert not dimensions_are_placeholder(dims)


def test_gaps_move_points_off_experience_onto_communication():
    dims = allocate_dimension_scores(
        30,
        gaps=[
            {"skill": "软件实施经验", "gap": "缺少实操", "current_level": "无软件实施经验", "priority": "high"},
            {"skill": "需求调研", "gap": "方法不足", "current_level": "能力不足", "priority": "medium"},
            {"skill": "系统部署调试", "gap": "缺少部署", "current_level": "无系统部署调试经验", "priority": "medium"},
        ],
        missing=["软件实施经验", "需求调研", "系统部署调试", "政务项目经验"],
        matched=["沟通能力", "办公软件", "学习能力"],
        summary="沟通与文档能力尚可，缺软件实施经验",
        fit_notes="沟通交流能力较强 办公软件熟练",
    )
    assert sum(dims.values()) == _target(30)
    assert dims["experience_relevance"] < dims["skills_overlap"]
    assert dims["language_requirement"] > dims["seniority"]
    assert dims["salary_match"] == dims["location_match"] == 3
    for key, mx in _DIM_MAX.items():
        assert 0 <= dims[key] <= mx


def test_batch_score_without_dimensions_is_a_breakdown_of_overall():
    got = _sanitize_batch_score({
        "overall": 30,
        "summary": "沟通与文档能力尚可，缺软件实施经验",
        "keywords": ["沟通能力"],
        "missing_skills": ["软件实施经验"],
    })
    assert got["overall"] == 30
    assert sum(got[k] for k in _DIM_MAX) == _target(30)
    assert not dimensions_are_placeholder(got)


def test_batch_score_keeps_model_shape_and_fits_overall():
    got = _sanitize_batch_score({
        "overall": 30,
        "background_match": 8,
        "skills_overlap": 24,
        "experience_relevance": 6,
        "seniority": 8,
        "language_requirement": 9,
        "company_score": 5,
        "salary_match": 5,
        "location_match": 5,
        "culture_workload_match": 5,
        "summary": "经历偏弱",
    })
    assert sum(got[k] for k in _DIM_MAX) == _target(30)
    assert got["experience_relevance"] < got["skills_overlap"]
    assert got["language_requirement"] > got["salary_match"]
