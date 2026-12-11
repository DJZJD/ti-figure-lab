"""Export canonical TiFM drafts and complete standard review workbooks."""
import argparse
import json
from pathlib import Path

from backend.tifm_export import (
    load_workbook_contract,
    write_package,
)
from backend.tifm_schema import DEFAULT_VOCABULARY, load_contract, load_json


ROOT = Path(__file__).resolve().parents[1]


def source_path(source_root, paper):
    return source_root / paper / "round 2 output" / (
        f"TiFM_{paper}_master_self_contained_v0.1.json"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", action="append", type=Path, default=[])
    parser.add_argument("--source-root", type=Path)
    parser.add_argument(
        "--papers",
        nargs="+",
        default=["P008", "P016", "P017", "P019", "P020", "P021"],
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "outputs/tifm-standard-packages",
    )
    parser.add_argument("--vocabulary", type=Path, default=DEFAULT_VOCABULARY)
    args = parser.parse_args()

    paths = list(args.master)
    if args.source_root:
        paths.extend(source_path(args.source_root, paper) for paper in args.papers)
    if not paths:
        parser.error("Provide --master or --source-root.")
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise SystemExit("Missing master files: " + ", ".join(missing))
    if args.output_root.exists():
        raise SystemExit("Output root already exists; use a new directory.")

    contract = load_contract()
    workbook_contract = load_workbook_contract(master_contract=contract)
    vocabulary = load_json(args.vocabulary) if args.vocabulary.is_file() else None
    results = []
    for path in paths:
        result = write_package(
            path,
            args.output_root,
            contract=contract,
            workbook_contract=workbook_contract,
            vocabulary=vocabulary,
        )
        results.append(result)
        print(json.dumps({
            "paper": result["paper_short_id"],
            "archive": result["archive"],
            "sheet_rows": result["sheet_rows"],
            "audit": result["audit_summary"],
        }, ensure_ascii=False))

    batch = {
        "schema": "tifigure-tifm-standard-package-batch/1",
        "master_contract": contract["schema"],
        "master_contract_version": contract["version"],
        "workbook_contract": workbook_contract["schema"],
        "workbook_contract_version": workbook_contract["version"],
        "paper_count": len(results),
        "packages": results,
        "notice": (
            "Structural export only; scientific correctness and downstream-reader "
            "compatibility remain unverified."
        ),
    }
    batch_path = args.output_root / "batch-manifest.json"
    batch_path.write_text(
        json.dumps(batch, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "papers": len(results),
        "output_root": str(args.output_root),
        "batch_manifest": str(batch_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
