"""G-P1 derived profile: empty, sparse, mixed, and soft-delete recomputation."""
from __future__ import annotations

from src.timeline.events import record_timeline_event


def _register(client, email: str):
    resp = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "password123", "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _growth(client, headers):
    resp = client.get("/v1/timeline/growth", headers=headers)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def test_empty_profile_is_low_and_stores_a_row(client):
    user_id, headers = _register(client, "gp1-empty@test.com")
    body = _growth(client, headers)
    assert body["confidence"] == "low"
    assert body["event_count"] == 0
    assert body["evidence_refs"] == []
    assert body["data_density"] == 0
    assert body["version"] == "derived_profile_v1"
    assert body["motivation_pattern"]["status"] == "not_inferred"
    assert body["skill_vector"]["by_event_kind"] == {}

    with client.application._db.get_conn() as conn:
        row = conn.execute(
            "SELECT confidence_overall, data_density FROM derived_profiles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    assert row["confidence_overall"] == "low"
    assert row["data_density"] == 0


def test_sparse_check_in_is_cited(client):
    _, headers = _register(client, "gp1-sparse@test.com")
    created = client.post(
        "/v1/timeline/events",
        headers=headers,
        json={"event_kind": "check_in", "title": "本周签到"},
    )
    assert created.status_code == 201
    event_id = created.get_json()["id"]

    body = _growth(client, headers)
    assert body["confidence"] == "low"
    assert body["event_count"] == 1
    assert "本周记录" in body["message"] or "项目" in body["message"]
    assert [ref["id"] for ref in body["evidence_refs"]] == [event_id]
    assert body["skill_vector"]["by_event_kind"]["check_in"] > 0
    dims = {d["id"]: d for d in body["dimensions"]}
    assert dims["action_density"]["max"] == 5
    assert "满分" in dims["action_density"]["hint"]


def test_hypothesis_decays_below_self_report_after_several_months(client):
    user_id, headers = _register(client, "gp1-mixed@test.com")
    db = client.application._db
    record_timeline_event(
        db,
        user_id,
        "initial_hypothesis",
        "quiz",
        source_ref="gp1-hyp",
        title="起始画像",
        summary="起始判断",
        payload={"label": "initial_hypothesis"},
        signal_quality="hypothesis",
        confidence=0.4,
        weight_role="hypothesis",
        occurred_at="2026-01-15T09:00:00",
    )
    for month in range(1, 8):
        created = client.post(
            "/v1/timeline/events",
            headers=headers,
            json={
                "event_kind": "check_in",
                "title": f"2026-{month:02d}",
                "occurred_at": f"2026-{month:02d}-15T09:00:00",
            },
        )
        assert created.status_code == 201, created.get_json()

    body = _growth(client, headers)
    assert body["hypothesis_present"] is True
    assert body["event_count"] == 8
    assert body["confidence"] == "building"
    assert body["hypothesis_weight_cap"] == 0.1
    by_kind = {ref["event_kind"]: ref for ref in body["evidence_refs"]}
    assert by_kind["initial_hypothesis"]["weight"] == round(0.4 * 0.1, 4)
    assert by_kind["initial_hypothesis"]["weight"] < by_kind["check_in"]["weight"]


def test_soft_delete_and_supersede_drop_out_on_recompute(client):
    _, headers = _register(client, "gp1-delete@test.com")
    first = client.post(
        "/v1/timeline/events",
        headers=headers,
        json={"event_kind": "check_in", "title": "旧签到"},
    )
    second = client.post(
        "/v1/timeline/events",
        headers=headers,
        json={"event_kind": "project_record", "title": "项目"},
    )
    assert first.status_code == 201 and second.status_code == 201
    old_id = first.get_json()["id"]
    project_id = second.get_json()["id"]

    before = _growth(client, headers)
    assert before["event_count"] == 2

    deleted = client.delete(f"/v1/timeline/events/{old_id}", headers=headers)
    assert deleted.status_code == 200
    after_delete = _growth(client, headers)
    assert after_delete["event_count"] == 1
    assert old_id not in {ref["id"] for ref in after_delete["evidence_refs"]}

    patched = client.patch(
        f"/v1/timeline/events/{project_id}",
        headers=headers,
        json={"title": "修正后的项目"},
    )
    assert patched.status_code == 200
    new_id = patched.get_json()["id"]
    after_patch = _growth(client, headers)
    cited = {ref["id"] for ref in after_patch["evidence_refs"]}
    assert project_id not in cited
    assert new_id in cited
    assert after_patch["event_count"] == 1


def test_three_users_do_not_share_evidence(client):
    ids = []
    for name in ("gp1-a@test.com", "gp1-b@test.com", "gp1-c@test.com"):
        _, headers = _register(client, name)
        if name != "gp1-c@test.com":
            created = client.post(
                "/v1/timeline/events",
                headers=headers,
                json={"event_kind": "check_in", "title": name},
            )
            assert created.status_code == 201
        body = _growth(client, headers)
        ids.append({ref["id"] for ref in body["evidence_refs"]})

    assert ids[0] and ids[1]
    assert ids[0].isdisjoint(ids[1])
    assert ids[2] == set()
