"""Rank downloaded papers for holdout-set review."""
import argparse
import csv
import json
from pathlib import Path

from backend.paper_screen import screen_paper


def load_candidates(path):
    if not path:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return {
            row["candidate_id"].upper(): row
            for row in csv.DictReader(stream)
        }


def pdf_text(path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--candidates", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--codes", nargs="+")
    args = parser.parse_args()

    candidates = load_candidates(args.candidates)
    requested = {value.upper() for value in args.codes} if args.codes else None
    rows = []
    for folder in sorted(args.root.glob("C*")):
        if not folder.is_dir() or (requested and folder.name.upper() not in requested):
            continue
        organized = folder / "organized"
        pdf = organized / f"{folder.name.upper()}_paper.pdf"
        if not pdf.is_file():
            pdf = next(iter(folder.glob("*.pdf")), None)
        if not pdf:
            continue
        manifest_path = organized / f"{folder.name.upper()}_manifest.json"
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.is_file() else {}
        )
        result = screen_paper(pdf_text(pdf), manifest)
        candidate = candidates.get(folder.name.upper(), {})
        rows.append({
            "candidate_id": folder.name.upper(),
            "title": candidate.get("title", ""),
            "doi": candidate.get("doi", ""),
            "score": result["score"],
            "recommendation": result["recommendation"],
            "inclusion_status": result["inclusion_status"],
            "included": result["included"],
            "review_flags": ";".join(result["review_flags"]),
            "measurement_readiness": result["measurement_readiness"],
            "available_properties": ";".join(
                result["data_coverage"]["available_properties"]
            ),
            "missing_properties": ";".join(
                result["data_coverage"]["missing_properties"]
            ),
            "source_status": result["material_source"]["status"],
            "source_review_required": result["material_source"]["review_required"],
            "image_count": result["images"]["image_count"],
            "high_resolution_images": result["images"]["high_resolution_images"],
            "scale_hint_images": result["images"]["scale_hint_images"],
            "orientations": ";".join(result["orientations"]),
            "has_xrd": bool(result["modalities"]["XRD"]),
            "xrd_mode": result["xrd_mode"],
            "has_tensile": bool(result["properties"]["tensile_strength"]),
            "has_impact": bool(result["properties"]["impact"]),
            "has_fracture_toughness": bool(result["properties"]["fracture_toughness"]),
            "kic_standard": result["kic_standard"],
            "has_kic_validity_evidence": len(result["kic_validity_evidence"]) > 0,
            "pdf": str(pdf),
            "details": result,
        })
    rows.sort(key=lambda row: (-row["score"], row["candidate_id"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({
            "schema": "tifigure-paper-screen-score/1",
            "papers": rows,
            "notice": (
                "Screening scores prioritize manual review only. They are not "
                "scientific validation or measured extraction accuracy."
            ),
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with args.output.with_suffix(".csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = [
            "candidate_id", "title", "doi", "score", "recommendation",
            "inclusion_status", "included", "review_flags", "measurement_readiness",
            "source_status", "source_review_required",
            "available_properties", "missing_properties", "image_count",
            "high_resolution_images", "scale_hint_images", "orientations",
            "has_xrd", "xrd_mode", "has_tensile", "has_impact",
            "has_fracture_toughness", "kic_standard",
            "has_kic_validity_evidence", "pdf",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows([
            {field: row[field] for field in fields}
            for row in rows
        ])
    print(json.dumps({
        "papers": len(rows),
        "top": [
            {
                "id": row["candidate_id"],
                "score": row["score"],
                "recommendation": row["recommendation"],
            }
            for row in rows
        ],
        "output": str(args.output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
