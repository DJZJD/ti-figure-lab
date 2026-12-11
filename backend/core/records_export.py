"""Export normalized extraction records without losing conditions or evidence."""

import csv
import io
import json

from .contracts import DocumentBundle
from .table_export import FORMATS


def _data(bundle):
    return bundle.model_dump(mode="json") if isinstance(bundle, DocumentBundle) else bundle


def _single_line(value):
    return " ".join(str(value or "").split())


def _compact_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _headers():
    return [
        "record_id",
        "table_id",
        "row_index",
        "column_index",
        "sample_id",
        "sample_label",
        "quantity",
        "field_path",
        "raw_value",
        "normalized_value",
        "unit",
        "unit_status",
        "value_status",
        "uncertainty_text",
        "uncertainty_kind",
        "conditions",
        "profile_fields",
        "evidence_page",
        "review_status",
        "review_revision",
        "review_hash",
        "evidence_bbox_scope",
    ]


def _row(record):
    evidence = record.get("evidence") or []
    return [
        record.get("record_id"),
        record.get("table_id"),
        record.get("row_index"),
        record.get("column_index"),
        ";".join(record.get("sample_ids") or []),
        ";".join(record.get("sample_labels") or []),
        record.get("quantity"),
        record.get("field_path"),
        record.get("raw_value"),
        record.get("normalized_value"),
        record.get("unit"),
        record.get("unit_status"),
        record.get("value_status"),
        record.get("uncertainty_text"),
        record.get("uncertainty_kind"),
        _compact_json(record.get("conditions") or {}),
        _compact_json(record.get("profile_fields") or {}),
        evidence[0].get("page") if evidence else None,
        record.get("review", {}).get("status"),
        record.get("review", {}).get("revision"),
        record.get("review", {}).get("record_hash"),
        evidence[0].get("bbox_scope") if evidence else None,
    ]


def serialize(bundle, format_name):
    normalized_format = str(format_name).casefold().strip()
    if normalized_format not in FORMATS:
        raise ValueError(f"Unsupported record export format: {format_name}")
    data = _data(bundle)
    records = data.get("records") or []
    if not records:
        raise ValueError("No bound extraction records are available.")
    if normalized_format == "json":
        return (
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode("utf-8")
    headers = _headers()
    rows = [_row(record) for record in records]
    if normalized_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        return output.getvalue().encode("utf-8")
    if normalized_format == "md":
        display = [
            "record_id",
            "sample_id",
            "quantity",
            "raw_value",
            "normalized_value",
            "unit",
            "value_status",
            "review_status",
        ]
        positions = [headers.index(name) for name in display]
        lines = [
            "# Bound extraction records",
            "",
            "| " + " | ".join(display) + " |",
            "| " + " | ".join("---" for _ in display) + " |",
        ]
        lines.extend(
            "| "
            + " | ".join(
                _single_line(row[position]).replace("|", "\\|")
                for position in positions
            )
            + " |"
            for row in rows
        )
        return ("\n".join(lines) + "\n").encode("utf-8")
    lines = [
        f"# document_id={data['document']['document_id']}",
        f"# record_count={len(rows)}",
        "\t".join(headers),
    ]
    lines.extend("\t".join(_single_line(value) for value in row) for row in rows)
    return ("\n".join(lines) + "\n").encode("utf-8")
