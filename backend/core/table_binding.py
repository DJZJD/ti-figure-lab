"""Bind reviewed table cells to samples, conditions and generic records."""

import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .contracts import (
    CellEvidenceRef,
    CoreModel,
    EvidenceRef,
    ExtractionRecord,
    ReviewState,
)
from .table_export import build_table_bundle


SCHEMA = "tifigure-core-table-binding/1"
TABLE_ID = re.compile(r"^[A-Za-z0-9-]{1,120}$")
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
PLAIN_NUMBER = re.compile(rf"^{NUMBER}$")
PLUS_MINUS = re.compile(rf"^({NUMBER})\s*(?:±|\+/-)\s*({NUMBER})$")
LOCK = threading.Lock()


class ColumnBinding(CoreModel):
    column_index: int = Field(ge=0, le=99)
    role: Literal["quantity", "sample_label", "condition", "ignore"]
    quantity: str = Field(default="", max_length=300)
    field_path: str | None = Field(default=None, max_length=300)
    condition_name: str = Field(default="", max_length=200)
    unit: str | None = Field(default=None, max_length=120)


class RowBinding(CoreModel):
    row_index: int = Field(ge=0, le=9999)
    sample_label: str = Field(default="", max_length=300)
    sample_id: str = Field(default="", max_length=300)
    conditions: dict[str, str] = Field(default_factory=dict)


class TableBindingRequest(CoreModel):
    expected_comparison_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_draft_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_binding_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    status: Literal["draft", "source_checked_values"]
    sample_column_index: int | None = Field(default=None, ge=0, le=99)
    profile_id: str | None = Field(default=None, max_length=100)
    columns: list[ColumnBinding] = Field(min_length=1, max_length=100)
    rows: list[RowBinding] = Field(min_length=1, max_length=10000)
    note: str = Field(min_length=3, max_length=4000)

    @model_validator(mode="after")
    def validate_indices(self):
        column_indices = [column.column_index for column in self.columns]
        row_indices = [row.row_index for row in self.rows]
        if len(column_indices) != len(set(column_indices)):
            raise ValueError("Column binding indices must be unique.")
        if len(row_indices) != len(set(row_indices)):
            raise ValueError("Row binding indices must be unique.")
        if self.sample_column_index is not None:
            sample = next(
                (
                    column
                    for column in self.columns
                    if column.column_index == self.sample_column_index
                ),
                None,
            )
            if sample is None or sample.role != "sample_label":
                raise ValueError(
                    "The selected sample column must have the sample_label role."
                )
        return self


def _path(root, table_id):
    if not TABLE_ID.fullmatch(str(table_id)):
        raise ValueError("Invalid table candidate ID.")
    return Path(root) / f"{table_id}.json"


def load(root, table_id):
    path = _path(root, table_id)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != SCHEMA:
        raise ValueError("Unsupported table binding artifact.")
    return payload.get("current")


def _hash_value(value):
    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _binding_hash(candidate, manual_entry, request, parent_binding_hash):
    return _hash_value(
        {
            "schema": SCHEMA,
            "table_candidate_id": candidate["table_candidate_id"],
            "candidate_comparison_hash": candidate["comparison_hash"],
            "manual_draft_hash": manual_entry["draft_hash"],
            "parent_binding_hash": parent_binding_hash,
            **request.model_dump(mode="json"),
        }
    )


def _validated_request(candidate, manual_entry, request):
    if request.expected_comparison_hash != candidate["comparison_hash"]:
        raise ValueError("Candidate comparison changed; refresh before binding values.")
    if request.expected_draft_hash != manual_entry["draft_hash"]:
        raise ValueError("Manual table changed; refresh before binding values.")
    if manual_entry.get("status") != "source_checked_structure":
        raise ValueError("Value binding requires a source-checked table structure.")
    width = len(manual_entry["columns"])
    height = len(manual_entry["rows"])
    expected_columns = set(range(width))
    submitted_columns = {column.column_index for column in request.columns}
    if submitted_columns != expected_columns:
        raise ValueError("Every table column requires exactly one binding.")
    submitted_rows = {row.row_index for row in request.rows}
    if submitted_rows != set(range(height)):
        raise ValueError("Every table row requires exactly one binding.")
    quantities = [column for column in request.columns if column.role == "quantity"]
    if not quantities:
        raise ValueError("At least one column must be bound as a quantity.")
    if request.status == "source_checked_values":
        for column in quantities:
            if not column.quantity.strip():
                raise ValueError(
                    f"Quantity column {column.column_index + 1} requires a quantity name."
                )
        for column in request.columns:
            if column.role == "condition" and not column.condition_name.strip():
                raise ValueError(
                    f"Condition column {column.column_index + 1} requires a condition name."
                )
        if request.sample_column_index is None:
            labels = [row.sample_label.strip() for row in request.rows]
            if any(not label for label in labels):
                raise ValueError("Every row requires a sample label.")
            if len(labels) != len(set(labels)):
                raise ValueError("Sample labels must be unique within the table.")
        else:
            labels = [
                str(manual_entry["rows"][row.row_index][request.sample_column_index]).strip()
                for row in request.rows
            ]
            if any(not label for label in labels):
                raise ValueError("The selected sample column contains an empty label.")
            if len(labels) != len(set(labels)):
                raise ValueError("Sample column labels must be unique within the table.")
    return request


def record(root, candidate, manual_entry, request):
    request = _validated_request(candidate, manual_entry, request)
    path = _path(root, candidate["table_candidate_id"])
    with LOCK:
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("schema") != SCHEMA:
                raise ValueError("Unsupported table binding artifact.")
            current = payload.get("current") or {}
            if current.get("manual_draft_hash") != manual_entry["draft_hash"]:
                raise ValueError("Manual table changed; a new binding history is required.")
            if not request.expected_binding_hash:
                raise ValueError("The current binding hash is required.")
            if request.expected_binding_hash != current.get("binding_hash"):
                raise ValueError("Table binding changed; refresh before saving.")
            parent_hash = current.get("binding_hash")
            revision = int(current.get("revision") or 0) + 1
        else:
            if request.expected_binding_hash:
                raise ValueError("No table binding exists for this candidate.")
            payload = {
                "schema": SCHEMA,
                "table_candidate_id": candidate["table_candidate_id"],
                "history": [],
            }
            parent_hash = None
            revision = 1
        binding_hash = _binding_hash(candidate, manual_entry, request, parent_hash)
        current = {
            "binding_id": str(uuid4()),
            "revision": revision,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "table_candidate_id": candidate["table_candidate_id"],
            "candidate_comparison_hash": candidate["comparison_hash"],
            "manual_draft_hash": manual_entry["draft_hash"],
            "parent_binding_hash": parent_hash,
            "binding_hash": binding_hash,
            "scope": "table_value_binding_not_scientific_or_statistical_validation",
            **request.model_dump(mode="json"),
        }
        payload["history"].append(current)
        payload["current"] = current
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
        return current


def _slug(value):
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")
    return text or "value"


def _parse_cell(raw):
    text = str(raw or "").strip()
    folded = text.casefold()
    statuses = {
        "not_reported": "not_reported",
        "not reported": "not_reported",
        "not_measured": "not_measured",
        "not measured": "not_measured",
        "not_applicable": "not_applicable",
        "not applicable": "not_applicable",
        "n/a": "not_applicable",
        "below_detection_limit": "below_detection_limit",
        "below detection limit": "below_detection_limit",
        "bdl": "below_detection_limit",
        "deferred": "deferred",
    }
    if folded in statuses:
        return {
            "normalized_value": None,
            "value_text": text,
            "value_status": statuses[folded],
            "uncertainty_text": "",
            "uncertainty_kind": "none",
        }
    if PLAIN_NUMBER.fullmatch(text):
        value = float(text)
        return {
            "normalized_value": value,
            "value_text": text,
            "value_status": "reported_numeric",
            "uncertainty_text": "",
            "uncertainty_kind": "none",
        }
    uncertainty = PLUS_MINUS.fullmatch(text)
    if uncertainty:
        center, spread = uncertainty.groups()
        return {
            "normalized_value": float(center),
            "value_text": center,
            "value_status": "reported_numeric",
            "uncertainty_text": spread,
            "uncertainty_kind": "unspecified",
        }
    return {
        "normalized_value": text or None,
        "value_text": text,
        "value_status": "reported_text" if text else "unknown",
        "uncertainty_text": "",
        "uncertainty_kind": "none",
    }


def resolve_cell_bbox(candidate, manual_entry, row_index, column_index):
    """Return a parser cell bbox only when the reviewed grid still matches it."""
    docling = candidate.get("docling") or {}
    source_rows = docling.get("rows") or []
    reviewed_rows = manual_entry.get("rows") or []
    reviewed_page = manual_entry.get("source_page") or candidate.get("page")
    if reviewed_page != candidate.get("page"):
        return None
    source_columns = candidate.get("column_count")
    if source_columns is None and source_rows:
        source_columns = len(source_rows[0])
    if source_columns is None or int(source_columns) != len(manual_entry.get("columns") or []):
        return None
    if any(len(row) != int(source_columns) for row in source_rows):
        return None
    cells = docling.get("cells") or []
    if len(source_rows) == len(reviewed_rows):
        source_row_index = row_index
    else:
        body_rows = set()
        for cell in cells:
            if cell.get("column_header") or cell.get("row_section"):
                continue
            try:
                start = int(cell["start_row_offset_idx"])
                end = int(cell["end_row_offset_idx"])
            except (KeyError, TypeError, ValueError):
                continue
            body_rows.update(range(start, end))
        body_rows = sorted(body_rows)
        if len(body_rows) != len(reviewed_rows):
            return None
        source_row_index = body_rows[row_index]
    for cell in cells:
        try:
            row_start = int(cell["start_row_offset_idx"])
            row_end = int(cell["end_row_offset_idx"])
            column_start = int(cell["start_col_offset_idx"])
            column_end = int(cell["end_col_offset_idx"])
            bbox = cell["bbox"]
        except (KeyError, TypeError, ValueError):
            continue
        if not (row_start <= source_row_index < row_end):
            continue
        if not (column_start <= column_index < column_end):
            continue
        try:
            resolved = {
                "l": float(bbox["l"]),
                "t": float(bbox["t"]),
                "r": float(bbox["r"]),
                "b": float(bbox["b"]),
            }
        except (KeyError, TypeError, ValueError):
            continue
        origin = str(bbox.get("coord_origin") or "BOTTOMLEFT").upper()
        if origin in {"BOTTOMLEFT", "TOPLEFT"}:
            resolved["coord_origin"] = origin
        return resolved
    return None


def _cell_image_url(page_image_url, row_index, column_index):
    if not page_image_url:
        return None
    separator = "&" if "?" in page_image_url else "?"
    return (
        f"{page_image_url}{separator}"
        f"cell_row={row_index + 1}&cell_column={column_index + 1}"
    )


def build_bundle(candidate, manual_entry, binding, *, profile=None, page_image_url=None):
    """Create generic records and explicit cell evidence from a saved binding."""
    if not binding:
        raise ValueError("No table binding is available.")
    if binding["manual_draft_hash"] != manual_entry["draft_hash"]:
        raise ValueError("Binding belongs to a different manual table revision.")
    base = build_table_bundle(candidate, manual_entry, profile=profile, page_image_url=page_image_url)
    profile_id = binding.get("profile_id")
    if profile is None and profile_id:
        profile = None
    column_by_index = {
        item["column_index"]: item for item in binding["columns"]
    }
    row_by_index = {item["row_index"]: item for item in binding["rows"]}
    condition_columns = [
        item for item in binding["columns"] if item["role"] == "condition"
    ]
    quantity_columns = [
        item for item in binding["columns"] if item["role"] == "quantity"
    ]
    sample_column_index = binding.get("sample_column_index")
    table_bbox = (candidate.get("docling") or {}).get("page_bbox")
    page = manual_entry.get("source_page") or candidate.get("page")
    caption = manual_entry.get("source_caption") or candidate.get("caption")
    review = ReviewState(
        status=binding["status"],
        revision=int(binding["revision"]),
        record_hash=binding["binding_hash"],
        scope=binding["scope"],
        note=binding.get("note", ""),
    )
    records = []
    cell_evidence = []
    for row_index, row in enumerate(manual_entry["rows"]):
        row_binding = row_by_index[row_index]
        if sample_column_index is None:
            sample_label = row_binding["sample_label"].strip()
        else:
            sample_label = str(row[sample_column_index]).strip()
        sample_id = row_binding.get("sample_id", "").strip() or sample_label
        conditions = {
            key: str(value).strip()
            for key, value in row_binding.get("conditions", {}).items()
            if key.strip() and str(value).strip()
        }
        for column_index, column_binding in column_by_index.items():
            if column_binding["role"] != "condition":
                continue
            name = column_binding["condition_name"].strip() or _slug(
                manual_entry["columns"][column_index]["label"]
            )
            value = str(row[column_index]).strip()
            if value:
                unit = (
                    column_binding["unit"]
                    if column_binding.get("unit") is not None
                    else manual_entry["columns"][column_index].get("unit", "")
                )
                conditions[name] = f"{value} {unit}".strip()
        for column_binding in quantity_columns:
            column_index = column_binding["column_index"]
            raw_value = str(row[column_index])
            parsed = _parse_cell(raw_value)
            cell_bbox = resolve_cell_bbox(
                candidate, manual_entry, row_index, column_index
            )
            evidence_bbox = cell_bbox or table_bbox
            bbox_scope = "cell" if cell_bbox else ("table" if table_bbox else "none")
            unit = (
                column_binding["unit"]
                if column_binding.get("unit") is not None
                else manual_entry["columns"][column_index].get("unit", "")
            )
            field_path = column_binding.get("field_path") or None
            profile_fields = {}
            if profile is not None and field_path:
                profile_fields[field_path] = parsed["normalized_value"]
            evidence = EvidenceRef(
                artifact=f"table-cell:{candidate['table_candidate_id']}:r{row_index + 1}:c{column_index + 1}",
                page=page,
                caption=caption,
                bbox=evidence_bbox,
                bbox_scope=bbox_scope,
                page_image_url=_cell_image_url(page_image_url, row_index, column_index),
                record_hash=binding["binding_hash"],
                note=(
                    f"Row {row_index + 1}, column {column_index + 1}; "
                    f"bbox scope {bbox_scope}; {binding['scope']}"
                ),
            )
            records.append(
                ExtractionRecord(
                    record_id=f"{candidate['table_candidate_id']}-R{row_index + 1}-C{column_index + 1}",
                    table_id=candidate["table_candidate_id"],
                    row_index=row_index,
                    column_index=column_index,
                    quantity=column_binding["quantity"].strip()
                    or _slug(manual_entry["columns"][column_index]["label"]),
                    field_path=field_path,
                    raw_value=raw_value,
                    normalized_value=parsed["normalized_value"],
                    value_text=parsed["value_text"],
                    unit=unit,
                    unit_status="reported" if unit else "not_reported",
                    value_status=parsed["value_status"],
                    uncertainty_text=parsed["uncertainty_text"],
                    uncertainty_kind=parsed["uncertainty_kind"],
                    sample_labels=[sample_label],
                    sample_ids=[sample_id],
                    conditions=conditions,
                    profile_fields=profile_fields,
                    evidence=[evidence],
                    review=review,
                )
            )
            cell_evidence.append(
                CellEvidenceRef(
                    row_index=row_index,
                    column_index=column_index,
                    evidence=evidence,
                    review=review,
                )
            )
    table = base.tables[0].model_copy(update={"cell_evidence": cell_evidence})
    return base.model_copy(
        update={
            "tables": [table],
            "records": records,
            "profile_id": profile.id if profile else binding.get("profile_id"),
        }
    )
