import copy
import importlib
import json
import sys

import pytest
from fastapi.testclient import TestClient

from backend import figure_review as review


def result():
    return {
        "points": [
            {"id": "p1", "sample_label": "A", "curve_label": "lower"},
            {"id": "p2", "sample_label": "A", "curve_label": "lower"},
            {"id": "p3", "sample_label": "B", "curve_label": "upper"},
        ]
    }


def project(status="accepted", revision=3):
    return {
        "revision": revision,
        "document": {
            "measurements": [
                {"id": "p1", "status": status},
                {"id": "p2", "status": status},
                {"id": "p3", "status": status},
            ]
        },
    }


def request(**changes):
    values = dict(
        expected_job_revision=7,
        workspace_revision=3,
        axis_checked=True,
        binding_checked=True,
        points_checked=True,
        decision="save",
        reviewer="Human reviewer",
        note="Checked against the source crop.",
    )
    values.update(changes)
    return review.ReviewUpdate(**values)


def test_full_panel_review_is_bound_to_workspace_and_keeps_history(tmp_path):
    first = review.record(
        tmp_path, "graph", "panel-001", result(), project(), request()
    )
    assert first["status"] == "reviewed"
    assert first["progress"]["accepted_points"] == 3
    assert first["progress"]["curves_total"] == 2
    assert first["progress"]["axes_checked"] == 2
    assert first["progress"]["curves_checked"] == 2
    assert len(first["geometry_sha256"]) == 64

    second = review.record(
        tmp_path,
        "graph",
        "panel-001",
        result(),
        project(),
        request(note="Second review note."),
    )
    assert second["review_id"] != first["review_id"]
    manifest = json.loads((tmp_path / "review.json").read_text("utf-8"))
    assert manifest["current"]["review_id"] == second["review_id"]
    assert manifest["history"][-1]["review_id"] == first["review_id"]

    stale = review.effective(second, 4)
    assert stale["status"] == "needs_recheck"
    assert "revision 3" in stale["stale_reason"]


def test_points_check_rejects_pending_or_empty_workspace(tmp_path):
    with pytest.raises(ValueError, match="Every retained workspace point"):
        review.record(
            tmp_path,
            "graph",
            "panel-001",
            result(),
            project(status="needs_review"),
            request(),
        )
    with pytest.raises(ValueError, match="reject the panel"):
        review.record(
            tmp_path,
            "xrd",
            "panel-001",
            {"measurements": [{"id": "peak-1"}]},
            {"revision": 3, "document": {"measurements": []}},
            request(),
        )


def test_partial_review_and_decorated_state_report_progress_without_approval(tmp_path):
    partial = review.record(
        tmp_path,
        kind="xrd",
        panel_id="panel-001",
        result={"measurements": [{"id": "peak-1", "sample_label": "A", "curve_label": "trace A"}]},
        project={"revision": 3, "document": {"measurements": [{"id": "peak-1", "status": "accepted"}]}},
        request=request(axis_checked=True, binding_checked=False, points_checked=False),
    )
    assert partial["status"] == "partial"
    assert partial["progress"]["axes_checked"] == 1
    assert partial["progress"]["curves_checked"] == 0
    state = {
        "graph_run": {"panels": []},
        "vision_runs": {
            "xrd": {
                "kind": "xrd",
                "panels": [
                    {
                        "id": "panel-001",
                        "project_id": "workspace-1",
                        "review": partial,
                        "result": {"measurements": [{"id": "peak-1"}]},
                    }
                ],
            }
        },
    }
    decorated = review.decorate_state(
        state,
        lambda project_id: {"revision": 4, "document": {"measurements": []}}
        if project_id
        else None,
    )
    panel = decorated["vision_runs"]["xrd"]["panels"][0]
    assert panel["review"]["status"] == "needs_recheck"
    assert panel["review"]["progress"]["pending_points"] == 0


def test_panel_review_api_records_and_marks_stale_after_workspace_change(tmp_path, monkeypatch):
    monkeypatch.setenv("TIFIGURE_DATA", str(tmp_path / "data"))
    sys.modules.pop("backend.app", None)
    server = importlib.import_module("backend.app")
    state = {
        "id": "a" * 32,
        "revision": 7,
        "status": "awaiting_review",
        "graph_run": {
            "id": "b" * 32,
            "status": "awaiting_review",
            "panels": [
                {
                    "id": "panel-001",
                    "page": 1,
                    "locator": "Fig. 1",
                    "status": "needs_review",
                    "project_id": "workspace-1",
                    "result": result(),
                }
            ],
        },
    }
    current = {"revision": 3}
    monkeypatch.setattr(server.paper_jobs, "snapshot", lambda root, ident: copy.deepcopy(state))
    monkeypatch.setattr(
        server.paper_graphs,
        "panel",
        lambda root, ident, panel_id: (
            tmp_path,
            state["graph_run"],
            state["graph_run"]["panels"][0],
            result(),
            tmp_path / "panel-001",
        ),
    )

    def update(folder, run):
        state["graph_run"]["panels"][0] = run["panels"][0]

    monkeypatch.setattr(server.paper_graphs, "update", update)
    monkeypatch.setattr(
        server,
        "_paper_workspace_snapshot",
        lambda project_id: (
            {"revision": current["revision"], "document": project()["document"]}
            if project_id
            else None
        ),
    )
    with TestClient(server.app, headers={"X-TiFigure-Client": "workbench"}) as client:
        response = client.post(
            f"/api/paper-jobs/{state['id']}/figures/graph/panel-001/review",
            json=request().model_dump(),
        )
        assert response.status_code == 200, response.text
        panel = response.json()["graph_run"]["panels"][0]
        assert panel["review"]["status"] == "reviewed"
        assert panel["review"]["progress"]["accepted_points"] == 3

        current["revision"] = 4
        stale = client.get(f"/api/paper-jobs/{state['id']}").json()
        assert stale["graph_run"]["panels"][0]["review"]["status"] == "needs_recheck"

