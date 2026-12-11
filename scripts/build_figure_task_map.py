"""Build a local task map for attached paper figures without model calls."""
import argparse
import csv
import json
import re
from pathlib import Path

from backend.figure_tasks import classify_figure


def captions_from_text(text):
    compact = re.sub(r"\s+", " ", text or "")
    matches = list(re.finditer(
        r"(?i)(?:Figure|Fig\.)\s*(\d+)\s*[.:]?",
        compact,
    ))
    captions = {}
    for index, match in enumerate(matches):
        number = int(match.group(1))
        if number in captions:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(compact)
        captions[number] = compact[match.start():min(end, match.start() + 900)]
    return captions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs-root", type=Path, required=True)
    parser.add_argument("--import-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    imported = json.loads(args.import_manifest.read_text(encoding="utf-8"))
    rows = []
    for entry in imported.get("results", []):
        code = entry.get("candidate_id")
        job_id = entry.get("job_id")
        if not code or not job_id:
            continue
        job = args.jobs_root / job_id
        external = job / "external-figures"
        manifest_path = external / f"{code}_manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for image in manifest.get("images", []):
                caption = image.get("caption_in_pdf") or ""
                figure_class, task = classify_figure(caption)
                rows.append({
                    "candidate_id": code,
                    "job_id": job_id,
                    "source_kind": "publisher_image",
                    "figure_number": image.get("figure_number", ""),
                    "source_file": image.get("organized_file", ""),
                    "width_px": image.get("width_px", ""),
                    "height_px": image.get("height_px", ""),
                    "figure_class": figure_class,
                    "recommended_task": task,
                    "caption": caption,
                    "status": "local_classification_candidate",
                })
        else:
            full_text = job / "source" / "full.md"
            captions = captions_from_text(
                full_text.read_text(encoding="utf-8") if full_text.is_file() else ""
            )
            for number, caption in sorted(captions.items()):
                figure_class, task = classify_figure(caption)
                rows.append({
                    "candidate_id": code,
                    "job_id": job_id,
                    "source_kind": "pdf_embedded_pending",
                    "figure_number": number,
                    "source_file": "",
                    "width_px": "",
                    "height_px": "",
                    "figure_class": figure_class,
                    "recommended_task": task,
                    "caption": caption,
                    "status": "local_classification_candidate",
                })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({
            "schema": "tifigure-figure-task-map/1",
            "records": rows,
            "notice": (
                "Local caption-based task classification only. Image identity, "
                "panel bounds, calibration and scientific meaning require review."
            ),
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with args.output.with_suffix(".csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = list(rows[0]) if rows else [
            "candidate_id", "job_id", "source_kind", "figure_number",
            "source_file", "width_px", "height_px", "figure_class",
            "recommended_task", "caption", "status",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({
        "records": len(rows),
        "task_counts": {
            task: sum(row["recommended_task"] == task for row in rows)
            for task in sorted({row["recommended_task"] for row in rows})
        },
        "output": str(args.output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
