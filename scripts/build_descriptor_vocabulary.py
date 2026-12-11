"""Build a controlled descriptor vocabulary from the approved and backup sheets."""
import argparse
import hashlib
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "configs/tifm-descriptor-vocabulary.json"
SOURCE_SHEETS = ("精选", "备份")
CJK = re.compile(r"[\u3400-\u9fff]")


def infer_category(term):
    value = term.casefold()
    if value.endswith("_structure") or value in {
        "bimodal_structure",
        "trimodal_structure",
        "widmanstatten_structure",
        "equiaxed_structure",
        "basketweave_structure",
    }:
        return "microstructure_class"
    if any(token in value for token in ("boundary", "interface")):
        return "spatial_feature"
    if any(token in value for token in (
        "slip", "dislocation", "twin", "crack", "damage", "pore", "defect"
    )):
        return "mechanism_or_defect"
    if any(token in value for token in (
        "equiaxed", "globular", "lamellar", "acicular", "platelet",
        "colony", "lath", "needle", "basketweave", "crossed",
    )):
        return "morphology"
    if any(token in value for token in (
        "phase", "alpha", "beta", "martensite", "constituent",
    )):
        return "phase_or_constituent"
    return "unclassified"


def split_aliases(text):
    aliases = []
    notes = []
    for part in re.split(r"[,，;；]\s*", text or ""):
        value = re.sub(r"\s+", " ", part).strip()
        if not value:
            continue
        if CJK.search(value):
            notes.append(value)
        else:
            aliases.append(value)
    return aliases, notes


def find_term_table(sheet):
    for row in sheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.strip() == "标准规范单词":
                alias_cell = sheet.cell(row=cell.row, column=cell.column + 1)
                return cell.column, cell.row, alias_cell.value
    raise ValueError(f"Term header not found in sheet {sheet.title!r}.")


def build(workbook_path):
    try:
        from openpyxl import load_workbook
    except ModuleNotFoundError as error:
        raise SystemExit(
            "openpyxl is required. Install requirements-paper.txt before rebuilding."
        ) from error

    raw_hash = hashlib.sha256(workbook_path.read_bytes()).hexdigest()
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    terms = {}
    source_cells = {}
    for sheet_name in SOURCE_SHEETS:
        if sheet_name not in workbook.sheetnames:
            raise ValueError(f"Required sheet {sheet_name!r} is missing.")
        sheet = workbook[sheet_name]
        canonical_column, header_row, alias_header = find_term_table(sheet)
        if not isinstance(alias_header, str) or "可能" not in alias_header:
            raise ValueError(f"Alias header missing in sheet {sheet_name!r}.")
        for row in range(header_row + 1, sheet.max_row + 1):
            value = sheet.cell(row=row, column=canonical_column).value
            if not isinstance(value, str) or not value.strip():
                continue
            canonical = re.sub(r"\s+", " ", value).strip()
            aliases, notes = split_aliases(
                sheet.cell(row=row, column=canonical_column + 1).value
            )
            entry = terms.setdefault(canonical, {
                "term_id": canonical,
                "canonical_term": canonical,
                "aliases": [],
                "category": infer_category(canonical),
                "status": "candidate",
                "source_sheets": [],
                "notes": [],
            })
            entry["aliases"] = sorted(set(entry["aliases"]) | set(aliases))
            entry["notes"] = sorted(set(entry["notes"]) | set(notes))
            if sheet_name not in entry["source_sheets"]:
                entry["source_sheets"].append(sheet_name)
            if sheet_name == "精选":
                entry["status"] = "approved"
            source_cells.setdefault(canonical, []).append(
                f"{sheet_name}!{sheet.cell(row=row, column=canonical_column).coordinate}"
            )
    workbook.close()

    for canonical, entry in terms.items():
        entry["source_sheets"] = sorted(entry["source_sheets"])
        entry["source_cells"] = source_cells[canonical]

    ordered = [terms[key] for key in sorted(terms)]
    status_counts = {}
    category_counts = {}
    for entry in ordered:
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1
        category_counts[entry["category"]] = category_counts.get(entry["category"], 0) + 1
    return {
        "schema": "tifigure-descriptor-vocabulary/1",
        "version": "1.0.0",
        "source_workbook": workbook_path.name,
        "source_sha256": raw_hash,
        "source_sheets": list(SOURCE_SHEETS),
        "excluded_sheets": ["制定中", "组织定量描述标准", " ASTM E399合格检验"],
        "policy": {
            "selected_sheet_status": "approved",
            "backup_only_status": "candidate",
            "working_sheet_status": "not_imported",
            "final_labels_only_approved": True,
            "sample_ids_process_conditions_and_measurements_are_not_descriptors": True,
        },
        "counts": {
            "terms": len(ordered),
            "statuses": dict(sorted(status_counts.items())),
            "categories": dict(sorted(category_counts.items())),
        },
        "terms": ordered,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workbook",
        type=Path,
        required=True,
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = build(args.workbook)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(args.output),
        **result["counts"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
