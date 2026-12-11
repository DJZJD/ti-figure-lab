"""Panel-level review state for archived graph and XRD proposals.

The workspace document is editable evidence, not an approval record.  This
module keeps the three independent checks that matter for a digitized panel:
axis calibration, sample/curve binding, and the retained point/peak geometry.
Every saved review is bound to one workspace revision.  A later workspace save
therefore makes the review stale instead of silently carrying an old approval
forward.
"""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


REVIEW_SCHEMA = "figure-panel-review/1"
ReviewStatus = Literal[
    "unreviewed", "partial", "reviewed", "rejected", "deferred", "needs_recheck"
]


class ReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    expected_job_revision: int = Field(ge=1)
    workspace_revision: int = Field(ge=1)
    axis_checked: bool = False
    binding_checked: bool = False
    points_checked: bool = False
    decision: Literal["save", "reject", "defer"] = "save"
    reviewer: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=4000)

    @field_validator("reviewer", "note")
    @classmethod
    def strip_text(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def require_reviewer_for_recorded_decision(self):
        if not self.reviewer.strip():
            raise ValueError("A reviewer is required for every recorded panel decision.")
        return self


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def empty_review():
    return {
        "schema_version": REVIEW_SCHEMA,
        "review_id": None,
        "status": "unreviewed",
        "axis_checked": False,
        "binding_checked": False,
        "points_checked": False,
        "reviewer": "",
        "note": "",
        "workspace_revision": None,
        "geometry_sha256": None,
        "updated_at": None,
    }


def current(panel):
    review = panel.get("review") if isinstance(panel, dict) else None
    if not isinstance(review, dict) or review.get("schema_version") != REVIEW_SCHEMA:
        return empty_review()
    merged = empty_review()
    merged.update({key: review.get(key) for key in merged})
    if merged["status"] not in {
        "unreviewed", "partial", "reviewed", "rejected", "deferred", "needs_recheck"
    }:
        merged["status"] = "unreviewed"
    for key in ("axis_checked", "binding_checked", "points_checked"):
        merged[key] = bool(merged.get(key))
    return merged


def _curve_keys(kind, result):
    keys = set()
    rows = result.get("points") if kind == "graph" else result.get("measurements")
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sample = str(row.get("sample_label") or row.get("sample") or "").strip()
        curve = str(row.get("curve_label") or row.get("label") or "").strip()
        keys.add((sample, curve))
    return keys


def progress(kind, result, project=None):
    """Return display-only review progress, never an approval decision."""
    document = (project or {}).get("document") or {}
    measurements = document.get("measurements") or []
    accepted = sum(1 for row in measurements if row.get("status") == "accepted")
    pending = sum(1 for row in measurements if row.get("status") != "accepted")
    proposed = len(result.get("points") or []) if kind == "graph" else len(result.get("measurements") or [])
    return {
        "axes_checked": 0,
        "axes_total": 2 if kind == "graph" else 1,
        "curves_checked": 0,
        "curves_total": len(_curve_keys(kind, result)),
        "proposed_points": proposed,
        "workspace_points": len(measurements),
        "accepted_points": accepted,
        "pending_points": pending,
    }


def with_progress(review, panel_progress):
    result = deepcopy(review)
    result["progress"] = {
        **panel_progress,
        "axes_checked": 2 if panel_progress["axes_total"] == 2 and review.get("axis_checked") else (
            1 if panel_progress["axes_total"] == 1 and review.get("axis_checked") else 0
        ),
        "curves_checked": panel_progress["curves_total"] if review.get("binding_checked") else 0,
    }
    return result


def effective(review, workspace_revision):
    result = deepcopy(review)
    saved_revision = result.get("workspace_revision")
    if result.get("status") == "reviewed" and saved_revision is None:
        result["status"] = "needs_recheck"
        result["stale_reason"] = "A reviewed panel must be bound to a workspace revision."
    if saved_revision is not None and workspace_revision != saved_revision:
        result["status"] = "needs_recheck"
        result["stale_reason"] = (
            f"Panel review was saved at workspace revision {saved_revision}; "
            f"current workspace revision is {workspace_revision}."
        )
    if result.get("status") == "reviewed" and not all(
        result.get(key) for key in ("axis_checked", "binding_checked", "points_checked")
    ):
        result["status"] = "needs_recheck"
        result["stale_reason"] = "A reviewed panel must retain all three independent checks."
    return result


def _status(request):
    if request.decision == "reject":
        return "rejected"
    if request.decision == "defer":
        return "deferred"
    if request.axis_checked and request.binding_checked and request.points_checked:
        return "reviewed"
    if request.axis_checked or request.binding_checked or request.points_checked:
        return "partial"
    return "unreviewed"


def _write_manifest(path, current_record, history):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": REVIEW_SCHEMA,
        "current": current_record,
        "history": history[-100:],
    }
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    temporary.replace(path)


def record(panel_dir, kind, panel_id, result, project, request):
    panel_progress = progress(kind, result, project)
    if request.points_checked:
        if panel_progress["pending_points"]:
            raise ValueError(
                "Every retained workspace point must be accepted or removed before the point check can be recorded."
            )
        if panel_progress["proposed_points"] and not panel_progress["accepted_points"]:
            raise ValueError(
                "The point check cannot be recorded when no proposed point remains accepted; reject the panel instead."
            )
    document = project.get("document") or {}
    geometry_sha256 = _digest(
        {
            "result": result,
            "workspace_revision": project.get("revision"),
            "graph": document.get("graph"),
            "measurements": document.get("measurements") or [],
        }
    )
    review_id = uuid4().hex
    status = _status(request)
    current_record = {
        "schema_version": REVIEW_SCHEMA,
        "review_id": review_id,
        "status": status,
        "axis_checked": request.axis_checked,
        "binding_checked": request.binding_checked,
        "points_checked": request.points_checked,
        "reviewer": request.reviewer,
        "note": request.note,
        "workspace_revision": request.workspace_revision,
        "geometry_sha256": geometry_sha256,
        "updated_at": _now(),
        "progress": panel_progress,
    }
    current_record["progress"] = with_progress(current_record, panel_progress)["progress"]
    manifest_path = Path(panel_dir) / "review.json"
    history = []
    if manifest_path.is_file():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            history = list(existing.get("history") or [])
            previous = existing.get("current")
            if isinstance(previous, dict) and previous.get("review_id"):
                history.append(previous)
        except (OSError, ValueError, TypeError):
            history = []
    _write_manifest(manifest_path, current_record, history)
    return current_record


def decorate_state(state, workspace_loader: Callable[[str | None], dict | None]):
    """Attach effective review status and progress to every figure panel."""
    graph = state.get("graph_run") or {}
    for panel in graph.get("panels") or []:
        project = workspace_loader(panel.get("project_id"))
        review = effective(current(panel), (project or {}).get("revision"))
        panel["review"] = with_progress(
            review, progress("graph", panel.get("result") or {}, project)
        )
        panel["review_progress"] = panel["review"]["progress"]
    for run in (state.get("vision_runs") or {}).values():
        kind = run.get("kind")
        if kind != "xrd":
            continue
        for panel in run.get("panels") or []:
            project = workspace_loader(panel.get("project_id"))
            review = effective(current(panel), (project or {}).get("revision"))
            panel["review"] = with_progress(
                review, progress("xrd", panel.get("result") or {}, project)
            )
            panel["review_progress"] = panel["review"]["progress"]
    return state


def core_state(panel, workspace_revision=None):
    """Translate the panel manifest into the material-neutral review contract."""
    review = effective(current(panel), workspace_revision)
    status = review.get("status")
    mapped = {
        "reviewed": "approved",
        "rejected": "rejected",
        "deferred": "deferred",
        "partial": "source_checked_structure",
        "needs_recheck": "draft",
    }.get(status, "draft")
    return {
        "status": mapped,
        "revision": int(review.get("workspace_revision") or 0),
        "scope": "panel_axis_binding_point_review" if status == "reviewed" else "panel_review_incomplete",
        "note": review.get("stale_reason") or review.get("note") or "",
    }

