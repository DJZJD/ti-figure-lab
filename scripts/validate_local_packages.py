"""Validate indexed local extraction workbooks and package manifests."""
import argparse
import csv
import io
import json
import zipfile
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]


def validate_package(candidate_id, archive_path, expected_rows):
    archive_path = Path(archive_path)
    if not archive_path.is_file():
        raise ValueError(f"Missing archive for {candidate_id}: {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"ZIP readback failed for {candidate_id}.")
        names = archive.namelist()
        workbook_name = next(
            name for name in names if name.endswith(".standard.xlsx")
        )
        manifest_name = next(name for name in names if name.endswith("/manifest.json"))
        canonical_name = next(
            name for name in names if name.endswith(".canonical.json")
        )
        workbook_raw = archive.read(workbook_name)
        manifest = json.loads(archive.read(manifest_name).decode("utf-8"))
        canonical = json.loads(archive.read(canonical_name).decode("utf-8"))
    workbook = load_workbook(io.BytesIO(workbook_raw), read_only=True, data_only=False)
    try:
        sheet = workbook["property_manual_extraction"]
        headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
        rows = list(sheet.iter_rows(min_row=2, values_only=True))
        none_cells = []
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.strip().casefold() == "none":
                    none_cells.append(cell.coordinate)
    finally:
        workbook.close()
    if len(rows) != expected_rows:
        raise ValueError(
            f"{candidate_id} workbook row mismatch: {len(rows)} != {expected_rows}"
        )
    if none_cells:
        raise ValueError(f"{candidate_id} contains literal none cells: {none_cells[:5]}")
    header_index = {name: index for index, name in enumerate(headers)}
    origins = Counter()
    statuses = Counter()
    confidences = Counter()
    missing_required = []
    for row_number, row in enumerate(rows, start=2):
        origin = row[header_index["data_origin"]]
        status = row[header_index["value_status"]]
        confidence = row[header_index["confidence"]]
        origins[str(origin)] += 1
        statuses[str(status)] += 1
        confidences[str(confidence)] += 1
        for column in ("sample_id", "property_name", "value", "unit", "source_figure_or_table"):
            value = row[header_index[column]]
            if value in (None, ""):
                missing_required.append(f"row {row_number}: {column}")
    if missing_required:
        raise ValueError(
            f"{candidate_id} has missing required values: {missing_required[:5]}"
        )
    if set(confidences) != {"pending_review"}:
        raise ValueError(
            f"{candidate_id} contains non-pending review confidence states: "
            f"{dict(confidences)}"
        )
    context = manifest.get("context") or {}
    if context.get("final_master") is not False:
        raise ValueError(f"{candidate_id} package is not marked as non-final.")
    if context.get("training_ready") is not False:
        raise ValueError(f"{candidate_id} package is not marked as training-unready.")
    if canonical.get("training_data_readiness", {}).get("eligible") is not False:
        raise ValueError(f"{candidate_id} canonical training eligibility is not false.")
    return {
        "candidate_id": candidate_id,
        "archive": str(archive_path.resolve()),
        "property_rows": len(rows),
        "fixed_columns": len(headers),
        "literal_none_cells": len(none_cells),
        "data_origin_counts": dict(sorted(origins.items())),
        "value_status_counts": dict(sorted(statuses.items())),
        "confidence_counts": dict(sorted(confidences.items())),
        "final_master": context.get("final_master"),
        "training_ready": context.get("training_ready"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--index",
        type=Path,
        default=ROOT / "outputs/holdout-extracted/index.csv",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "outputs/holdout-local-package-validation-20261104.json",
    )
    args = parser.parse_args()
    with args.index.open(encoding="utf-8", newline="") as stream:
        index = list(csv.DictReader(stream))
    records = [
        validate_package(
            row["candidate_id"],
            Path(row["archive"]),
            int(row["properties"]),
        )
        for row in index
    ]
    result = {
        "schema": "tifigure-local-package-validation/1",
        "paper_count": len(records),
        "property_count": sum(record["property_rows"] for record in records),
        "all_nonfinal": all(record["final_master"] is False for record in records),
        "all_training_unready": all(
            record["training_ready"] is False for record in records
        ),
        "literal_none_cells": sum(
            record["literal_none_cells"] for record in records
        ),
        "papers": records,
        "notice": (
            "Structural validation only. It does not establish scientific "
            "accuracy, final review approval or training suitability."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
