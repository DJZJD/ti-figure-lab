import json

from scripts.build_local_extraction_index import _package_for, build_index


def test_package_revision_selection_prefers_r2(tmp_path):
    root = tmp_path / "packages"
    (root / "C01").mkdir(parents=True)
    (root / "C01-r2").mkdir()
    (root / "C01" / "C01.zip").write_bytes(b"old")
    (root / "C01-r2" / "C01.zip").write_bytes(b"new")
    revision, version, archive = _package_for("C01", root)
    assert revision == 2
    assert version == "C01-r2"
    assert archive.read_bytes() == b"new"


def test_build_index_counts_packet_rows(tmp_path):
    candidates = tmp_path / "candidates"
    packages = tmp_path / "packages"
    candidates.mkdir()
    (packages / "C01").mkdir(parents=True)
    (packages / "C01" / "C01.zip").write_bytes(b"zip")
    packet = {
        "candidate_id": "C01",
        "samples": [{"sample_id": "S1"}],
        "properties": [{
            "sample_id": "S1",
            "property_name": "yield_strength",
            "value": 800,
            "data_origin": "author_reported",
        }],
        "coverage": {
            "tensile_strength": "available",
            "yield_strength": "available",
        },
        "review_status": "needs_review",
    }
    (candidates / "C01_property_candidates.json").write_text(
        json.dumps(packet), encoding="utf-8"
    )
    rows = build_index(candidates, packages)
    assert len(rows) == 1
    assert rows[0]["properties"] == 1
    assert rows[0]["samples"] == 1
    assert rows[0]["tensile"] == "available"
    assert rows[0]["data_origin_summary"] == "author_reported"
