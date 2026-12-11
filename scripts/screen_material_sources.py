"""Screen downloaded papers for conventional or additive/powder material sources."""
import argparse
import csv
import json
from pathlib import Path

from backend.material_source import classify_material_source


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
        text = pdf_text(pdf)
        result = classify_material_source(text)
        candidate = candidates.get(folder.name.upper(), {})
        evidence = (
            result["nonconventional_evidence"]
            + result["conventional_melt_evidence"]
            + result["wrought_evidence"]
        )
        rows.append({
            "candidate_id": folder.name.upper(),
            "title": candidate.get("title", ""),
            "doi": candidate.get("doi", ""),
            "source_status": result["status"],
            "review_required": result["review_required"],
            "evidence_terms": "; ".join(
                item["term"] for item in evidence
            ),
            "evidence_excerpt": " | ".join(
                item["evidence"] for item in evidence[:5]
            ),
            "pdf": str(pdf),
        })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({
            "schema": "tifigure-material-source-screen/1",
            "papers": rows,
            "notice": (
                "Keyword evidence is a screening aid only. Mixed, likely and "
                "unclear results require full-text review."
            ),
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with args.output.with_suffix(".csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = list(rows[0]) if rows else [
            "candidate_id", "title", "doi", "source_status",
            "review_required", "evidence_terms", "evidence_excerpt", "pdf",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({
        "papers": len(rows),
        "status_counts": {
            status: sum(row["source_status"] == status for row in rows)
            for status in sorted({row["source_status"] for row in rows})
        },
        "output": str(args.output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
