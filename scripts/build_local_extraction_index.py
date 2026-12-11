"""Index local property packets and select the newest package revision."""
import argparse
import csv
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _package_for(candidate_id, package_root):
    pattern = re.compile(rf"^{re.escape(candidate_id)}(?:-r(\d+))?$")
    matches = []
    for folder in package_root.iterdir():
        if not folder.is_dir():
            continue
        match = pattern.fullmatch(folder.name)
        if not match:
            continue
        revision = int(match.group(1) or 1)
        archive = folder / f"{candidate_id}.zip"
        if archive.is_file():
            matches.append((revision, folder.name, archive))
    if not matches:
        raise ValueError(f"No local package found for {candidate_id}.")
    revision, version_name, archive = max(matches)
    return revision, version_name, archive.resolve()


def _coverage_value(coverage, *names):
    for name in names:
        value = coverage.get(name)
        if value:
            return value
    return "not_reported"


def build_index(candidate_root, package_root):
    candidate_root = candidate_root.resolve()
    package_root = package_root.resolve()
    packets = sorted(candidate_root.glob("C*_property_candidates.json"))
    rows = []
    for packet_path in packets:
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        candidate_id = packet["candidate_id"]
        revision, version_name, archive = _package_for(candidate_id, package_root)
        coverage = packet.get("coverage") or {}
        rows.append({
            "candidate_id": candidate_id,
            "properties": len(packet.get("properties") or []),
            "samples": len(packet.get("samples") or []),
            "tensile": _coverage_value(coverage, "tensile_strength"),
            "impact": _coverage_value(coverage, "impact_toughness"),
            "fracture_toughness": _coverage_value(coverage, "fracture_toughness"),
            "xrd": _coverage_value(coverage, "xrd"),
            "package_revision": revision,
            "package_version": version_name,
            "packet": str(packet_path.resolve()),
            "archive": str(archive),
            "review_status": packet.get("review_status", "needs_review"),
            "data_origin_summary": "; ".join(sorted({
                str(record.get("data_origin") or "author_reported")
                for record in packet.get("properties") or []
            })),
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidate-root",
        type=Path,
        default=ROOT / "outputs/holdout-extracted",
    )
    parser.add_argument(
        "--package-root",
        type=Path,
        default=ROOT / "outputs/holdout-local-packages",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=ROOT / "outputs/holdout-extracted/index.csv",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=ROOT / "outputs/holdout-local-extraction-summary-20261104.json",
    )
    args = parser.parse_args()
    rows = build_index(args.candidate_root, args.package_root)
    if not rows:
        raise SystemExit("No local extraction packets were found.")
    fieldnames = list(rows[0])
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "schema": "tifigure-holdout-local-extraction-summary/1",
        "paper_count": len(rows),
        "sample_count": sum(row["samples"] for row in rows),
        "property_count": sum(row["properties"] for row in rows),
        "all_need_review": all(
            row["review_status"] == "needs_review" for row in rows
        ),
        "papers": rows,
        "notice": (
            "Coverage counts are local candidates only. They do not certify "
            "scientific correctness or training readiness."
        ),
    }
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
