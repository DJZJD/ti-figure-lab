import csv
import importlib
import io
import json
import sys

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend import curve_trace
from backend import paper_jobs as pj
from backend.core import figure_adapter, figure_export


QUOTE = "Fig. 1 shows the measured property versus aging time for alloy A."


def graph_result(sha):
    return {
        "status": "needs_review",
        "selection": {
            "page": 1,
            "locator": "Fig. 1",
            "quantity": "property",
        },
        "transform": {
            "page": 1,
            "crop_width": 1000,
            "crop_height": 1000,
            "crop_sha256": sha,
            "model_box": {
                "left": 50,
                "top": 50,
                "right": 950,
                "bottom": 950,
            },
        },
        "plot": {
            "plot_bounds": {
                "left": 100,
                "top": 100,
                "right": 900,
                "bottom": 900,
            },
            "x_axis": {
                "title": "Aging time",
                "unit": "h",
                "ticks": [
                    {"x": 100, "y": 900, "value": 0},
                    {"x": 900, "y": 900, "value": 100},
                    {"x": 500, "y": 900, "value": 50},
                ],
            },
            "y_axis": {
                "title": "Property",
                "unit": "MPa",
                "ticks": [
                    {"x": 100, "y": 900, "value": 0},
                    {"x": 100, "y": 100, "value": 100},
                    {"x": 100, "y": 500, "value": 50},
                ],
            },
        },
        "points": [
            {
                "id": "marker-001",
                "pixel": {"x": 340, "y": 420},
                "x": 30,
                "y": 60,
                "sample_label": "Alloy A",
                "curve_label": "Aging curve",
                "binding_evidence": "Verified legend.",
                "status": "needs_review",
            }
        ],
        "tick_checks": {
            "x": {
                "check_tick": {"x": 500, "y": 900, "value": 50},
                "predicted_value": 50,
                "pixel_residual": 0,
                "tolerance_px": 3,
                "meaning": "Internal consistency only.",
            }
        },
        "model_warnings": ["Fixture warning."],
        "pixel_refinement": True,
    }


def item():
    return {
        "id": "panel-001",
        "page": 1,
        "status": "needs_review",
        "validated_evidence": [
            {"page": 1, "role": "caption", "quote": QUOTE}
        ],
    }


def test_graph_adapter_prefers_saved_workspace_values_and_exports_evidence():
    sha = "a" * 64
    result = graph_result(sha)
    project = {
        "revision": 4,
        "document": {
            "graph": {
                "x": {
                    "points": [{"x": 100, "y": 900}, {"x": 900, "y": 900}],
                    "values": [0, 200],
                    "unit": "h",
                    "scale": "linear",
                },
                "y": {
                    "points": [{"x": 100, "y": 900}, {"x": 100, "y": 100}],
                    "values": [0, 100],
                    "unit": "MPa",
                    "scale": "linear",
                },
            },
            "measurements": [
                {
                    "id": "marker-001",
                    "kind": "point",
                    "points": [{"x": 348, "y": 420}],
                    "label": "Human corrected curve",
                    "sample": "Alloy A",
                    "status": "accepted",
                    "acquisition": "manual",
                    "note": "Human correction.",
                }
            ]
        },
        "results": {
            "measurements": [
                {
                    "id": "marker-001",
                    "valid": True,
                    "values": {"x": 62, "y": 60},
                }
            ]
        },
    }
    figure = figure_adapter.build_graph_figure(
        job_id="b" * 32,
        run_id="c" * 32,
        item=item(),
        result=result,
        artifact=f"graphs/{'c' * 32}/panel-001/crop.png",
        project=project,
    )

    point = figure.plot.series[0].points[0]
    assert point.x == 62
    assert point.pixel_x == 348
    assert point.review.status == "source_checked_values"
    assert figure.review.revision == 4
    assert figure.review.status == "draft"
    assert figure.plot.axes[0].ticks[1].value == 200
    assert figure.evidence[0].sha256 == sha
    assert figure.evidence[1].page_image_url.endswith("/pages/page-001.png")


def test_core_figure_exports_segmented_trace_without_promoting_it_to_observation():
    sha = "a" * 64
    image = Image.new("RGB", (1000, 1000), "white")
    from PIL import ImageDraw

    draw = ImageDraw.Draw(image)
    draw.line([(120, 500), (220, 420), (340, 460), (460, 380)], fill="black", width=3)
    result = graph_result(sha)
    trace_payload = curve_trace.analyze_image(
        image,
        result["plot"],
        curve_trace.TraceSettings(
            expected_job_revision=1,
            channel="dark",
            dark_threshold=80,
            min_component_width_percent=3,
        ),
        source_sha256=sha,
    )
    figure = figure_adapter.build_graph_figure(
        job_id="b" * 32,
        run_id="c" * 32,
        item=item(),
        result=result,
        artifact=f"graphs/{'c' * 32}/panel-001/crop.png",
        local_trace=trace_payload,
    )

    assert figure.plot.kind == "line_plot"
    trace_series = next(series for series in figure.plot.series if series.traces)
    assert trace_series.kind == "curve"
    assert trace_series.traces[0].review.status == "draft"
    first_point = trace_series.traces[0].segments[0].points[0]
    assert first_point.x is not None
    assert first_point.y is not None
    assert first_point.value_status == "calibrated"
    assert any(
        "not independent experiments" in warning
        for warning in trace_series.warnings
    )

    bundle = figure_adapter.build_document_bundle(
        {"id": "job-1", "paper": "C01", "filename": "C01.pdf"},
        [figure],
    )
    rows = list(csv.DictReader(io.StringIO(figure_export.serialize(bundle, "csv").decode("utf-8"))))
    trace_rows = [row for row in rows if row["row_kind"] == "trace_sample"]
    assert trace_rows
    assert trace_rows[0]["trace_id"].startswith("T")
    assert trace_rows[0]["segment_id"]
    assert trace_rows[0]["trace_source_sha256"] == sha
    assert trace_rows[0]["trace_review_status"] == "draft"


def test_graph_adapter_promotes_accepted_points_only_after_panel_review():
    sha = "a" * 64
    result = graph_result(sha)
    project = {
        "revision": 4,
        "document": {
            "graph": {
                "x": {"points": [{"x": 100, "y": 900}, {"x": 900, "y": 900}], "values": [0, 100], "unit": "h"},
                "y": {"points": [{"x": 100, "y": 900}, {"x": 100, "y": 100}], "values": [0, 100], "unit": "MPa"},
            },
            "measurements": [{"id": "marker-001", "kind": "point", "points": [{"x": 340, "y": 420}], "label": "Curve", "sample": "Alloy A", "status": "accepted"}],
        },
        "results": {"measurements": [{"id": "marker-001", "valid": True, "values": {"x": 30, "y": 60}}]},
    }
    panel_review = {
        "status": "reviewed",
        "axis_checked": True,
        "binding_checked": True,
        "points_checked": True,
        "workspace_revision": 4,
    }
    figure = figure_adapter.build_graph_figure(
        job_id="b" * 32,
        run_id="c" * 32,
        item=item(),
        result=result,
        artifact=f"graphs/{'c' * 32}/panel-001/crop.png",
        project=project,
        panel_review=panel_review,
    )
    assert figure.review.status == "approved"
    assert figure.plot.review.status == "approved"
    assert figure.plot.axes[0].review.status == "approved"
    assert figure.plot.series[0].review.status == "approved"
    assert figure.plot.series[0].points[0].review.status == "approved"


def test_xrd_adapter_keeps_rejected_candidates_without_inventing_intensity():
    result = {
        "transform": {
            "page": 2,
            "crop_width": 1000,
            "crop_height": 1000,
            "crop_sha256": "d" * 64,
        },
        "proposal": {
            "x_axis": {
                "title": "2-theta",
                "unit": "deg",
                "ticks": [
                    {"x": 100, "y": 900, "value": 20},
                    {"x": 900, "y": 900, "value": 100},
                    {"x": 500, "y": 900, "value": 60},
                ],
            }
        },
        "document": {
            "measurements": [
                {
                    "id": "peak-001",
                    "kind": "point",
                    "points": [{"x": 400, "y": 500}],
                    "sample": "A",
                    "label": "lower trace",
                    "status": "needs_review",
                    "acquisition": "model_vision",
                }
            ]
        },
        "measurements": [
            {
                "id": "peak-001",
                "valid": True,
                "values": {"x": 50},
                "units": {"x": "deg"},
            }
        ],
        "provenance": [
            {
                "id": "peak-001",
                "method": "local_candidate_model_binding",
            }
        ],
        "calibration_check": {
            "image_first_candidates": [
                {
                    "id": "candidate-001",
                    "x": 400,
                    "y": 500,
                    "two_theta_deg": 50,
                },
                {
                    "id": "candidate-002",
                    "x": 650,
                    "y": 300,
                    "two_theta_deg": 75,
                },
            ]
        },
        "binding": {
            "decisions": [
                {
                    "candidate_id": "candidate-001",
                    "decision": "keep",
                    "sample_label": "A",
                    "curve_label": "lower trace",
                    "evidence": "Legend A.",
                },
                {
                    "candidate_id": "candidate-002",
                    "decision": "reject",
                    "sample_label": "",
                    "curve_label": "",
                    "evidence": "Text artifact.",
                },
            ]
        },
        "warnings": ["Review peak identity."],
    }
    evidence_item = {
        **item(),
        "page": 2,
        "validated_evidence": [
            {"page": 2, "role": "caption", "quote": QUOTE}
        ],
    }
    figure = figure_adapter.build_xrd_figure(
        job_id="e" * 32,
        run_id="f" * 32,
        item=evidence_item,
        result=result,
        artifact=f"vision/{'f' * 32}/panel-001/crop.png",
    )

    assert figure.kind == "xrd_pattern"
    assert figure.plot.axes[0].unit == "deg"
    peaks = figure.plot.series[0].points
    candidates = figure.plot.series[1].points
    assert peaks[0].x == 50
    assert peaks[0].y is None
    assert peaks[0].peak.intensity_value is None
    assert peaks[0].peak.intensity_status == "not_reported"
    assert peaks[0].peak.fwhm_value is None
    assert peaks[0].peak.fwhm_status == "not_reported"
    assert candidates[0].review.status == "draft"
    assert candidates[1].review.status == "rejected"

    bundle = figure_adapter.build_document_bundle(
        {"id": "job-1", "paper": "C01", "filename": "C01.pdf"}, [figure]
    )
    rows = list(
        csv.reader(io.StringIO(figure_export.serialize(bundle, "csv").decode("utf-8")))
    )
    assert rows[0][0] == "figure_id"
    assert any(row[8] == "peak_candidate" and row[23] == "rejected" for row in rows[1:])
    header = rows[0]
    peak_row = next(row for row in rows[1:] if row[header.index("point_id")] == "peak-001")
    assert peak_row[header.index("peak_position_2theta")] == "50.0"
    assert peak_row[header.index("peak_intensity_status")] == "not_reported"
    assert peak_row[header.index("peak_fwhm_status")] == "not_reported"

    project_document = json.loads(json.dumps(result["document"]))
    project_document["measurements"][0]["status"] = "accepted"
    project_document["measurements"][0]["peak"] = {
        "intensity_value": 100,
        "intensity_unit": "%",
        "intensity_basis": "relative",
        "intensity_status": "reported_numeric",
        "fwhm_value": 0.24,
        "fwhm_unit": "deg",
        "fwhm_status": "derived_numeric",
        "source_method": "digitized_graph",
        "confidence": "medium",
        "confidence_note": "Curve separated around the labelled apex.",
    }
    reviewed = figure_adapter.build_xrd_figure(
        job_id="e" * 32,
        run_id="a" * 32,
        item=evidence_item,
        result=result,
        artifact=f"vision/{'a' * 32}/panel-001/crop.png",
        project={
            "revision": 2,
            "document": project_document,
            "results": {"measurements": result["measurements"]},
        },
        panel_review={
            "status": "reviewed",
            "reviewer": "reviewer-1",
            "workspace_revision": 2,
        },
    )
    reviewed_peak = reviewed.plot.series[0].points[0].peak
    assert reviewed_peak.intensity_value == 100
    assert reviewed_peak.intensity_basis == "relative"
    assert reviewed_peak.fwhm_value == 0.24
    assert reviewed_peak.source_method == "digitized_graph"
    assert reviewed_peak.review.status == "approved"


def test_core_figure_api_exports_archived_graph_panel(tmp_path, monkeypatch):
    monkeypatch.setenv("TIFIGURE_DATA", str(tmp_path / "data"))
    sys.modules.pop("backend.app", None)
    app = importlib.import_module("backend.app")

    def fake_parse(raw, folder):
        Image.new("RGB", (1000, 1000), "white").save(folder / "pages/page-001.png")
        return [
            {
                "page": 1,
                "text": QUOTE,
                "words": [],
                "width": 1000,
                "height": 1000,
                "image_width": 1000,
                "image_height": 1000,
                "image": "pages/page-001.png",
                "native_text_usable": True,
            }
        ]

    monkeypatch.setattr(app.paper_jobs, "parse_pdf", fake_parse)
    state = app.paper_jobs.create(
        app.PAPER_JOBS,
        b"%PDF-1.4\nfixture",
        "fixture.pdf",
        "C01",
        "Fixture requirements",
    )
    folder = app.paper_jobs.job_path(app.PAPER_JOBS, state["id"])
    run_id = "1" * 32
    panel_dir = folder / "graphs" / run_id / "panel-001"
    panel_dir.mkdir(parents=True)
    crop = Image.new("RGB", (1000, 1000), "white")
    draw = ImageDraw.Draw(crop)
    draw.line(
        [(120, 520), (260, 430), (430, 470), (620, 350), (860, 400)],
        fill="black",
        width=3,
    )
    crop.save(panel_dir / "crop.png")
    sha = app.paper_jobs.digest((panel_dir / "crop.png").read_bytes())
    result = graph_result(sha)
    app.paper_jobs.write_json(panel_dir / "result.json", result)
    state = app.paper_jobs.snapshot(app.PAPER_JOBS, state["id"])
    state["revision"] += 1
    state["graph_run"] = {
        "id": run_id,
        "status": "awaiting_review",
        "panels": [item()],
    }
    app.paper_jobs.write_json(folder / "job.json", state)

    with TestClient(app.app, headers={"X-TiFigure-Client": "workbench"}) as api:
        response = api.get(f"/api/core/paper-jobs/{state['id']}/figures")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["figures"][0]["kind"] == "marker_plot"
        assert payload["figures"][0]["plot"]["series"][0]["points"][0]["x"] == 30

        exported = api.get(
            f"/api/core/paper-jobs/{state['id']}/figures/graph/panel-001/export/csv"
        )
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-disposition"].endswith("panel-001.csv\"")
        assert exported.text.splitlines()[0].startswith("figure_id,figure_kind")

        collection = api.get(
            f"/api/core/paper-jobs/{state['id']}/figures/export/json"
        )
        assert collection.status_code == 200, collection.text
        assert collection.json()["figures"][0]["artifact_sha256"] == sha

        traced = api.post(
            f"/api/paper-jobs/{state['id']}/figures/graph/panel-001/trace",
            json={
                "expected_job_revision": state["revision"],
                "channel": "dark",
                "dark_threshold": 80,
                "min_component_width_percent": 2,
            },
        )
        assert traced.status_code == 200, traced.text
        traced_job = traced.json()
        trace_summary = traced_job["graph_run"]["panels"][0]["curve_trace"]
        assert trace_summary["traces"]
        trace_id = trace_summary["traces"][0]["trace_id"]

        trace_document = api.get(
            f"/api/paper-jobs/{state['id']}/figures/graph/panel-001/trace"
        )
        assert trace_document.status_code == 200, trace_document.text
        assert trace_document.json()["traces"][0]["segments"]

        reviewed = api.post(
            f"/api/paper-jobs/{state['id']}/figures/graph/panel-001/trace/{trace_id}/review",
            json={
                "expected_job_revision": traced_job["revision"],
                "geometry_checked": True,
                "calibration_checked": True,
                "gaps_checked": True,
                "reviewer": "fixture-reviewer",
                "note": "Synthetic fixture geometry checked.",
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        reviewed_summary = reviewed.json()["graph_run"]["panels"][0]["curve_trace"]
        assert reviewed_summary["traces"][0]["review"]["status"] == "reviewed"

        traced_export = api.get(
            f"/api/core/paper-jobs/{state['id']}/figures/graph/panel-001/export/csv"
        )
        assert traced_export.status_code == 200, traced_export.text
        traced_rows = list(csv.DictReader(io.StringIO(traced_export.text)))
        samples = [row for row in traced_rows if row["row_kind"] == "trace_sample"]
        assert samples
        assert samples[0]["trace_review_status"] == "approved"

        # A full paper archive carries the same structured geometry and review
        # states as the standalone export; trace review is not training approval.
        import zipfile
        import hashlib
        archived = api.get(f"/api/paper-jobs/{state['id']}/archive")
        assert archived.status_code == 200, archived.text
        with zipfile.ZipFile(io.BytesIO(archived.content)) as z:
            assert z.read('structured/figures.csv') == traced_export.content
            status = json.loads(z.read('structured/figure-status.json'))
            assert status['status'] == 'included'
            assert status['training_ready'] is False
            manifest = json.loads(z.read('archive-manifest.json'))
            for entry in manifest['files']:
                assert hashlib.sha256(z.read(entry['path'])).hexdigest() == entry['sha256']

        unified = api.get(f"/api/paper-jobs/{state['id']}/unified-package")
        assert unified.status_code == 200, unified.text
        with zipfile.ZipFile(io.BytesIO(unified.content)) as z:
            assert z.read('figures.csv') == traced_export.content
            assert json.loads(z.read('coverage.json'))['training_ready'] is False
            with zipfile.ZipFile(io.BytesIO(z.read('evidence-archive.zip'))) as evidence:
                assert 'source.pdf' in evidence.namelist()
