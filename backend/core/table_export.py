"""Convert reviewed table structures into portable core artifacts."""

import csv
import io
import json
from pathlib import Path

from .contracts import (
    DocumentBundle,
    DocumentMetadata,
    EvidenceRef,
    ExtractionTable,
    ReviewState,
    TableColumn,
)


FORMATS = {
    "json": ("application/json; charset=utf-8", "json"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "md": ("text/markdown; charset=utf-8", "md"),
    "txt": ("text/plain; charset=utf-8", "txt"),
}


def _single_line(value):
    return " ".join(str(value or "").split())


def _markdown_cell(value):
    return _single_line(value).replace("|", "\\|")


def _bundle_data(bundle):
    return bundle.model_dump(mode="json") if isinstance(bundle, DocumentBundle) else bundle


def build_table_bundle(candidate, manual_entry, *, profile=None, page_image_url=None):
    """Build a schema-neutral bundle from an explicitly reviewed manual table."""
    if not manual_entry:
        raise ValueError("No reviewed manual table structure is available.")
    candidate_id = manual_entry.get("table_candidate_id")
    if candidate_id != candidate.get("table_candidate_id"):
        raise ValueError("Manual table and candidate IDs do not match.")
    if manual_entry.get("candidate_comparison_hash") != candidate.get("comparison_hash"):
        raise ValueError("Candidate comparison changed; refresh before export.")

    review = ReviewState(
        status=manual_entry["status"],
        revision=int(manual_entry["revision"]),
        record_hash=manual_entry["draft_hash"],
        scope=manual_entry["scope"],
        note=manual_entry.get("note", ""),
    )
    evidence = EvidenceRef(
        artifact=f"table-candidate:{candidate_id}",
        page=manual_entry.get("source_page") or candidate.get("page"),
        caption=manual_entry.get("source_caption") or candidate.get("caption"),
        bbox=(candidate.get("docling") or {}).get("page_bbox"),
        bbox_scope="table" if (candidate.get("docling") or {}).get("page_bbox") else "none",
        page_image_url=page_image_url,
        record_hash=candidate.get("comparison_hash"),
        note=manual_entry.get("note", ""),
    )
    table = ExtractionTable(
        table_id=candidate_id,
        page=manual_entry.get("source_page") or candidate.get("page"),
        table_number=candidate.get("table_number"),
        caption=manual_entry.get("source_caption") or candidate.get("caption"),
        columns=[TableColumn.model_validate(column) for column in manual_entry["columns"]],
        rows=manual_entry["rows"],
        evidence=[evidence],
        review=review,
        warnings=list(candidate.get("integrity_flags") or []),
    )
    source = candidate.get("pdf")
    source_name = Path(source).name if isinstance(source, str) and source else None
    document = DocumentMetadata(
        document_id=str(candidate.get("candidate_id") or candidate_id),
        source_name=source_name,
        metadata={"table_candidate_id": candidate_id},
    )
    return DocumentBundle(
        document=document,
        profile_id=profile.id if profile else None,
        profile_version=profile.version if profile else None,
        tables=[table],
        warnings=list(candidate.get("integrity_flags") or []),
    )


def serialize(bundle, format_name):
    normalized_format = str(format_name).casefold().strip()
    if normalized_format not in FORMATS:
        raise ValueError(f"Unsupported table export format: {format_name}")
    data = _bundle_data(bundle)
    table = data["tables"][0]
    columns = table["columns"]
    labels = [
        f"{column['label']} ({column['unit']})" if column.get("unit") else column["label"]
        for column in columns
    ]
    if normalized_format == "json":
        return (
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode("utf-8")
    if normalized_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(labels)
        writer.writerows(table["rows"])
        return output.getvalue().encode("utf-8")
    if normalized_format == "md":
        lines = [
            f"# {_single_line(table.get('caption') or table['table_id'])}",
            "",
            f"- Table: `{table['table_id']}`",
            f"- Page: {table['page']}",
            f"- Review: `{table['review']['status']}`",
            "",
            "| " + " | ".join(_markdown_cell(label) for label in labels) + " |",
            "| " + " | ".join("---" for _ in labels) + " |",
        ]
        lines.extend(
            "| " + " | ".join(_markdown_cell(cell) for cell in row) + " |"
            for row in table["rows"]
        )
        return ("\n".join(lines) + "\n").encode("utf-8")
    lines = [
        f"# document_id={data['document']['document_id']}",
        f"# table_id={table['table_id']}",
        f"# page={table['page']}",
        f"# review_status={table['review']['status']}",
        f"# review_scope={table['review']['scope']}",
        "\t".join(_single_line(label) for label in labels),
    ]
    lines.extend("\t".join(_single_line(cell) for cell in row) for row in table["rows"])
    return ("\n".join(lines) + "\n").encode("utf-8")


def content_type(format_name):
    try:
        return FORMATS[str(format_name).casefold().strip()][0]
    except KeyError:
        raise ValueError(f"Unsupported table export format: {format_name}") from None
