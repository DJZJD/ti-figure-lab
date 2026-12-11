"""Build canonical TiFM drafts and complete standard review workbooks."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

from .tifm_schema import (
    audit_master,
    digest_bytes,
    load_contract,
    load_json,
    normalize_master,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORKBOOK_CONTRACT = ROOT / "configs/tifm-workbook-contract.json"
DEFAULT_VOCABULARY = ROOT / "configs/tifm-descriptor-vocabulary.json"


def load_workbook_contract(path=DEFAULT_WORKBOOK_CONTRACT, master_contract=None):
    contract = load_json(path)
    if contract.get("schema") != "tifigure-tifm-workbook-contract/1":
        raise ValueError("Unsupported TiFM workbook contract.")
    master_contract = master_contract or load_contract()
    if contract.get("master_contract") != master_contract.get("schema"):
        raise ValueError("Workbook and master contracts do not match.")
    names = []
    for sheet in contract.get("sheets", []):
        name = sheet.get("name")
        columns = sheet.get("columns")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("Workbook sheet names must be unique non-empty strings.")
        if not isinstance(columns, list) or not columns or len(columns) != len(set(columns)):
            raise ValueError(f"Invalid or duplicate columns in sheet {name!r}.")
        names.append(name)
    if names != [
        "EBSD_state",
        "image_scale_calibration",
        "image_file_manifest",
        "property_manual_extraction",
        "XRD",
        "microstructure_quantification",
    ]:
        raise ValueError("Workbook sheet order or names changed.")
    return contract


def _first(record, *keys):
    for key in keys:
        if key in record and record[key] is not None:
            return record[key]
    return None


def _join(value):
    if isinstance(value, list):
        return "; ".join(str(item) for item in value if item is not None)
    return value


def _image_index(master):
    return {
        record["image_id"]: record
        for record in master.get("image_records", [])
        if isinstance(record, dict) and isinstance(record.get("image_id"), str)
    }


def _linked_image(record, images):
    linked = record.get("linked_image_ids") or []
    if isinstance(linked, str):
        linked = [linked]
    for image_id in linked:
        if image_id in images:
            return images[image_id]
    image_id = record.get("image_id")
    return images.get(image_id, {})


def ebsd_rows(master):
    paper = master.get("paper_short_id")
    statuses = master.get("characterization_modality_status") or {}
    status = statuses.get("EBSD", statuses.get("ebsd"))
    deferred = [
        item for item in master.get("deferred_or_out_of_scope_items", [])
        if isinstance(item, dict) and str(item.get("modality", "")).upper() == "EBSD"
    ]
    if isinstance(status, dict):
        state = status.get("state") or "unknown"
        note = status.get("note")
    elif isinstance(status, str):
        state = status
        note = None
    elif deferred:
        state = deferred[0].get("status") or "unknown"
        note = deferred[0].get("reason")
    else:
        state = "unknown"
        note = None
    if not note and deferred:
        note = "; ".join(
            str(item.get("reason"))
            for item in deferred
            if item.get("reason")
        )
    action = {
        "no_ebsd_in_paper": "record_absent_status",
        "present_but_deferred_current_scope": "record_deferred_status_only",
        "present_and_extracted_current_scope": "inspect_extracted_records",
    }.get(state, "record_status_only")
    return [{
        "paper_short_id": paper,
        "modality": "EBSD",
        "state": state,
        "current_scope_action": action,
        "deferred_reason_or_note": note,
    }]


def scale_rows(master):
    images = _image_index(master)
    rows = []
    for record in master.get("scale_calibration_records", []):
        if not isinstance(record, dict):
            continue
        image = _linked_image(record, images)
        row = {
            **record,
            "paper_short_id": record.get("paper_short_id") or master.get("paper_short_id"),
            "canonical_image_file": _first(record, "canonical_image_file") or image.get("canonical_image_file"),
            "canonical_image_path": _first(record, "canonical_image_path") or image.get("canonical_image_path"),
            "parent_figure_id": _first(record, "parent_figure_id") or image.get("parent_figure_id"),
            "panel_id": _first(record, "panel_id") or image.get("panel_id"),
            "modality": _first(record, "modality") or image.get("modality"),
            "image_type": _first(record, "image_type") or image.get("image_type"),
            "image_width_px": _first(record, "image_width_px") or image.get("image_width_px"),
            "image_height_px": _first(record, "image_height_px") or image.get("image_height_px"),
        }
        rows.append(row)
    return rows


def image_rows(master):
    rows = []
    for record in master.get("image_records", []):
        if not isinstance(record, dict):
            continue
        linked = record.get("linked_sample_ids") or []
        first_sample = linked[0] if isinstance(linked, list) and linked else record.get("linked_sample_id")
        rows.append({
            **record,
            "paper_short_id": record.get("paper_short_id") or master.get("paper_short_id"),
            "linked_sample_ids": _join(linked),
            "linked_sample_label": _first(record, "linked_sample_label", "linked_sample_label_if_known"),
            "linked_sample_label_if_known": _first(record, "linked_sample_label_if_known", "linked_sample_label"),
            "linked_sample_id_if_known": _first(record, "linked_sample_id_if_known") or first_sample,
        })
    return rows


def property_rows(master):
    rows = []
    for record in master.get("sample_property_value_records", []):
        if not isinstance(record, dict):
            continue
        rows.append({
            **record,
            "paper_short_id": record.get("paper_short_id") or master.get("paper_short_id"),
            "sample_id_if_known": _first(record, "sample_id_if_known") or record.get("sample_id"),
            "source_original_microstructure": _first(
                record, "source_original_microstructure", "source_microstructure"
            ),
            "linked_image_ids": _join(record.get("linked_image_ids")),
            "test_specimen_context": record.get("test_specimen_context"),
        })
    return rows


def xrd_rows(master):
    rows = []
    for record in master.get("xrd_records", []):
        if not isinstance(record, dict):
            continue
        peaks = record.get("peaks") or [{}]
        for peak in peaks:
            if not isinstance(peak, dict):
                continue
            rows.append({
                "paper_short_id": record.get("paper_short_id") or master.get("paper_short_id"),
                "xrd_record_id": record.get("xrd_record_id"),
                "sample_id": record.get("sample_id"),
                "sample_label": record.get("sample_label"),
                "source_original_microstructure": _first(
                    record, "source_original_microstructure", "source_microstructure"
                ),
                "specimen_group_raw": record.get("specimen_group_raw"),
                "xrd_source_figure": _first(
                    record, "xrd_source_figure", "source_figure_or_table"
                ),
                "xrd_pattern_file": record.get("xrd_pattern_file"),
                "phase_identification": _first(
                    peak, "phase_identification"
                ) or record.get("phase_identification"),
                "peak_position_2theta": _first(
                    peak, "peak_position_2theta", "two_theta_deg"
                ),
                "peak_intensity": peak.get("peak_intensity"),
                "peak_fwhm": peak.get("peak_fwhm"),
                "unit": record.get("unit") or (peak.get("unit") or "deg" if peak else None),
                "value_status": record.get("value_status"),
                "extraction_method": record.get("extraction_method"),
                "confidence": peak.get("confidence") or record.get("confidence"),
                "notes": peak.get("notes") or record.get("note"),
                "linked_image_id": _first(
                    record, "linked_image_id", "linked_image_ids"
                ),
                "radiation_type": record.get("radiation_type"),
                "radiation_wavelength_nm": record.get("radiation_wavelength_nm"),
                "scan_range_2theta_deg": record.get("scan_range_2theta_deg"),
                "scan_rate_deg_per_min": record.get("scan_rate_deg_per_min"),
                "peak_id": peak.get("peak_id"),
                "normalized_intensity": peak.get("normalized_intensity"),
            })
    return rows


def quantification_rows(master):
    images = _image_index(master)
    rows = []
    for record in master.get("microstructure_quantification_records", []):
        if not isinstance(record, dict):
            continue
        image = _linked_image(record, images)
        rows.append({
            **record,
            "paper_short_id": record.get("paper_short_id") or master.get("paper_short_id"),
            "linked_image_ids": _join(record.get("linked_image_ids")),
            "canonical_image_file": _first(
                record, "canonical_image_file"
            ) or image.get("canonical_image_file"),
            "canonical_image_path": _first(
                record, "canonical_image_path"
            ) or image.get("canonical_image_path"),
            "parent_figure_id": _first(
                record, "parent_figure_id"
            ) or image.get("parent_figure_id"),
            "panel_id": _first(record, "panel_id") or image.get("panel_id"),
            "source_original_microstructure": _first(
                record, "source_original_microstructure", "source_microstructure"
            ),
            "specimen_group_raw": _first(
                record, "specimen_group_raw", "sample_label"
            ),
        })
    return rows


def workbook_rows(master):
    return {
        "EBSD_state": ebsd_rows(master),
        "image_scale_calibration": scale_rows(master),
        "image_file_manifest": image_rows(master),
        "property_manual_extraction": property_rows(master),
        "XRD": xrd_rows(master),
        "microstructure_quantification": quantification_rows(master),
    }


def _cell_value(value, missing_text="not_reported"):
    if value is None:
        return missing_text
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def build_workbook_bytes(master, workbook_contract=None):
    try:
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "openpyxl is required for standard workbook export. "
            "Install requirements-paper.txt."
        ) from error

    workbook_contract = workbook_contract or load_workbook_contract()
    all_rows = workbook_rows(master)
    workbook = Workbook()
    default = workbook.active
    missing_text = workbook_contract.get("missing_cell_text", "not_reported")
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    sheet_counts = {}
    for index, sheet_contract in enumerate(workbook_contract["sheets"]):
        name = sheet_contract["name"]
        columns = sheet_contract["columns"]
        sheet = default if index == 0 else workbook.create_sheet()
        sheet.title = name
        sheet.append(columns)
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center")
        rows = all_rows[name]
        sheet_counts[name] = len(rows)
        for row in rows:
            sheet.append([
                _cell_value(row.get(column), missing_text)
                for column in columns
            ])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{sheet.cell(1, len(columns)).coordinate}"
        for column_index, column in enumerate(columns, start=1):
            longest = max(
                [len(str(column))]
                + [
                    len(str(_cell_value(row.get(column), missing_text)))
                    for row in rows[:100]
                    if row.get(column) is not None
                ]
            )
            sheet.column_dimensions[
                sheet.cell(row=1, column=column_index).column_letter
            ].width = min(max(12, longest + 2), 60)
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    workbook.properties.title = (
        f"TiFM {master.get('paper_short_id') or 'paper'} standard review workbook"
    )
    workbook.properties.creator = "TiFigure Lab"
    buffer = io.BytesIO()
    workbook.save(buffer)
    raw = buffer.getvalue()

    check = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    expected = [sheet["name"] for sheet in workbook_contract["sheets"]]
    if check.sheetnames != expected:
        raise ValueError("Workbook readback sheet order mismatch.")
    for sheet_contract in workbook_contract["sheets"]:
        values = list(check[sheet_contract["name"]].iter_rows(
            min_row=1, max_row=1, values_only=True
        ))
        if not values or list(values[0]) != sheet_contract["columns"]:
            raise ValueError(f"Workbook readback header mismatch: {sheet_contract['name']}")
    check.close()
    return raw, sheet_counts


def build_canonical_export(master, contract=None, vocabulary=None):
    contract = contract or load_contract()
    vocabulary = vocabulary or (
        load_json(DEFAULT_VOCABULARY) if DEFAULT_VOCABULARY.is_file() else None
    )
    normalized, normalization = normalize_master(master, contract)
    audit = audit_master(master, contract, vocabulary)
    return normalized, normalization, audit


def build_manifest(
    source_master,
    master_raw,
    canonical_raw,
    workbook_raw,
    sheet_counts,
    audit,
    master_contract,
    workbook_contract,
    context=None,
):
    manifest = {
        "schema": "tifigure-tifm-standard-package/1",
        "source_master": source_master,
        "source_sha256": digest_bytes(master_raw),
        "canonical_sha256": digest_bytes(canonical_raw),
        "workbook_sha256": digest_bytes(workbook_raw),
        "master_contract": master_contract["schema"],
        "master_contract_version": master_contract["version"],
        "workbook_contract": workbook_contract["schema"],
        "workbook_contract_version": workbook_contract["version"],
        "paper_short_id": audit.get("paper_short_id"),
        "workbook_sheet_rows": sheet_counts,
        "audit_summary": {
            "missing_source_fields": len(audit["missing_source_fields"]),
            "aliases_used": len(audit["aliases_used"]),
            "conflicts": len(audit["conflicts"]),
            "type_mismatches": len(audit["type_mismatches"]),
            "coercions": len(audit["coercions"]),
            "unknown_top_level_fields": len(audit["unknown_top_level_fields"]),
            "unknown_nested_fields": len(audit["unknown_nested_fields"]),
            "literal_none_paths": len(audit["literal_none_paths"]),
            "descriptor_pending": (
                (audit.get("descriptor_audit") or {}).get(
                    "pending_global_descriptor_review", 0
                )
            ),
            "descriptor_unmatched_mentions": (
                (audit.get("descriptor_audit") or {}).get(
                    "unmatched_term_mentions", 0
                )
            ),
        },
        "notice": (
            "Canonical structural export only. It does not certify scientific "
            "correctness, final descriptor labels or downstream-reader compatibility."
        ),
    }
    if context is not None:
        manifest["context"] = context
    return manifest


def _write_master_package(
    master,
    master_raw,
    source_master,
    output_root,
    contract=None,
    workbook_contract=None,
    vocabulary=None,
    context=None,
):
    output_root = Path(output_root)
    paper = master.get("paper_short_id")
    if not isinstance(paper, str) or not paper:
        raise ValueError("Master paper_short_id is required.")
    folder = output_root / paper
    archive_path = output_root / f"{paper}.zip"
    if folder.exists() or archive_path.exists():
        raise ValueError(f"Output already exists for {paper}.")
    contract = contract or load_contract()
    workbook_contract = workbook_contract or load_workbook_contract(
        master_contract=contract
    )
    canonical, _, audit = build_canonical_export(
        master, contract=contract, vocabulary=vocabulary
    )
    canonical_raw = (
        json.dumps(canonical, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    workbook_raw, sheet_counts = build_workbook_bytes(
        canonical, workbook_contract
    )
    manifest = build_manifest(
        source_master,
        master_raw,
        canonical_raw,
        workbook_raw,
        sheet_counts,
        audit,
        contract,
        workbook_contract,
        context,
    )
    manifest_raw = (
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    folder.mkdir(parents=True)
    files = {
        f"{paper}.canonical.json": canonical_raw,
        f"{paper}.standard.xlsx": workbook_raw,
        "manifest.json": manifest_raw,
    }
    for name, raw in files.items():
        (folder / name).write_bytes(raw)
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in files.items():
            archive.writestr(f"{paper}/{name}", raw)
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Package ZIP readback failed.")
        for name, raw in files.items():
            if archive.read(f"{paper}/{name}") != raw:
                raise ValueError("Package ZIP content mismatch.")
    return {
        "paper_short_id": paper,
        "folder": str(folder),
        "archive": str(archive_path),
        "canonical_sha256": hashlib.sha256(canonical_raw).hexdigest(),
        "workbook_sha256": hashlib.sha256(workbook_raw).hexdigest(),
        "sheet_rows": sheet_counts,
        "audit_summary": manifest["audit_summary"],
    }


def write_package(
    master_path,
    output_root,
    contract=None,
    workbook_contract=None,
    vocabulary=None,
    context=None,
):
    master_path = Path(master_path)
    master_raw = master_path.read_bytes()
    master = json.loads(master_raw.decode("utf-8-sig"))
    return _write_master_package(
        master,
        master_raw,
        master_path.name,
        output_root,
        contract=contract,
        workbook_contract=workbook_contract,
        vocabulary=vocabulary,
        context=context,
    )


def write_generated_package(
    master,
    output_root,
    source_master,
    contract=None,
    workbook_contract=None,
    vocabulary=None,
    context=None,
):
    master_raw = (
        json.dumps(master, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    return _write_master_package(
        master,
        master_raw,
        source_master,
        output_root,
        contract=contract,
        workbook_contract=workbook_contract,
        vocabulary=vocabulary,
        context=context,
    )
