"""Build and review explicit relationships between table fragments."""
import hashlib
import json
import re
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


SCHEMA = "tifigure-table-fragment-comparison/1"
REVIEW_SCHEMA = "tifigure-table-fragment-review/1"
GROUP_ID = re.compile(r"^TF-[0-9a-f]{20}$")
MIN_SOURCE_REGION_INK = 0.004
REVIEW_LOCK = threading.Lock()


class FragmentReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_comparison_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: str = Field(
        pattern=(
            r"^(use_target_keep_fragment_evidence|merge_unique_rows_keep_evidence|"
            r"keep_fragments_separate|manual_merge_required|"
            r"reject_false_fragment_relationship)$"
        )
    )
    note: str = Field(min_length=3, max_length=2000)


def _normalized_cell(value):
    return " ".join(str(value or "").casefold().split())


def _row_key(row):
    return tuple(_normalized_cell(cell) for cell in row or [])


def _member(candidate, role):
    return {
        "role": role,
        "table_candidate_id": candidate["table_candidate_id"],
        "page": candidate["page"],
        "caption": candidate.get("caption"),
        "row_count": candidate.get("row_count"),
        "column_count": candidate.get("column_count"),
        "rows": candidate.get("docling", {}).get("rows") or [],
        "page_bbox": candidate.get("docling", {}).get("page_bbox"),
        "caption_bbox": candidate.get("docling", {}).get("caption_bbox"),
    }


def _source_region_evidence(candidate):
    """Check whether the assigned source page contains table-like ink."""
    source = Path(str(candidate.get("pdf") or ""))
    if not source.is_file():
        return {"available": False, "reason": "source_pdf_unavailable"}
    bbox = candidate.get("docling", {}).get("page_bbox")
    if not isinstance(bbox, dict):
        return {"available": False, "reason": "page_bbox_unavailable"}
    try:
        import pypdfium2 as pdfium
        from .table_candidate_review import _bbox_rectangle

        with pdfium.PdfDocument(str(source)) as document:
            page_number = int(candidate.get("page") or 0)
            if page_number < 1 or page_number > len(document):
                return {"available": False, "reason": "page_number_outside_pdf"}
            page = document[page_number - 1]
            try:
                width, height = page.get_width(), page.get_height()
                rectangle = _bbox_rectangle(bbox, height, 1.0)
                if rectangle is None:
                    return {"available": False, "reason": "page_bbox_invalid"}
                bitmap = page.render(scale=1.0)
                try:
                    image = bitmap.to_pil().convert("L")
                    left = max(0, int(rectangle[0]))
                    top = max(0, int(rectangle[1]))
                    right = min(image.width, int(rectangle[2] + 0.999))
                    bottom = min(image.height, int(rectangle[3] + 0.999))
                    if right <= left or bottom <= top:
                        return {"available": False, "reason": "page_bbox_empty"}
                    crop = image.crop((left, top, right, bottom))
                    histogram = crop.histogram()
                    fraction = sum(histogram[:220]) / (crop.width * crop.height)
                finally:
                    bitmap.close()
            finally:
                page.close()
    except (OSError, RuntimeError, ValueError, pdfium.PdfiumError) as err:
        return {"available": False, "reason": str(err)}
    return {
        "available": True,
        "ink_fraction": round(fraction, 6),
        "has_content": fraction >= MIN_SOURCE_REGION_INK,
        "threshold_not_table_certification": MIN_SOURCE_REGION_INK,
    }


def _comparison(source, target, relationship):
    source_rows = source.get("docling", {}).get("rows") or []
    target_rows = target.get("docling", {}).get("rows") or []
    source_keys = [_row_key(row) for row in source_rows]
    target_keys = [_row_key(row) for row in target_rows]
    source_body = source_keys[1:] if source_keys else []
    target_body_keys = target_keys[1:] if target_keys else []
    source_counts = Counter(source_body)
    target_counts = Counter(target_body_keys)
    source_body_set = set(source_body)
    target_body_set = set(target_body_keys)
    seen_source = Counter()
    missing_source_rows = []
    for index, row in enumerate(source_body):
        seen_source[row] += 1
        if seen_source[row] > target_counts[row]:
            missing_source_rows.append(index + 2)
    seen_target = Counter()
    target_only_rows = []
    for index, row in enumerate(target_body_keys):
        seen_target[row] += 1
        if seen_target[row] > source_counts[row]:
            target_only_rows.append(index + 2)
    repeated_source_rows = sorted(
        _display_row(row) for row, count in source_counts.items() if count > 1
    )
    repeated_target_rows = sorted(
        _display_row(row) for row, count in target_counts.items() if count > 1
    )
    source_occurrences_found = sum(
        min(count, target_counts[row]) for row, count in source_counts.items()
    )
    source_page_region = _source_region_evidence(source)
    target_page_region = _source_region_evidence(target)
    headers_match = bool(source_keys and target_keys and source_keys[0] == target_keys[0])
    columns_match = source.get("column_count") == target.get("column_count")
    source_region_missing = (
        source_page_region.get("available") is True
        and source_page_region.get("has_content") is False
    )
    source_is_subset = (
        relationship.get("type") == "row_subset_of"
        and headers_match
        and columns_match
        and not missing_source_rows
        and not source_region_missing
    )
    if source_region_missing:
        recommended = None
        action = "reject_false_fragment_relationship"
    elif source_is_subset:
        recommended = target["table_candidate_id"]
        action = "use_target_keep_fragment_evidence"
    elif headers_match and columns_match:
        recommended = None
        action = "review_unique_rows_before_merge"
    else:
        recommended = None
        action = "manual_merge_required"
    return {
        "relationship_type": relationship.get("type"),
        "declared_row_overlap": relationship.get("row_overlap"),
        "headers_match": headers_match,
        "column_counts_match": columns_match,
        "source_row_count": len(source_rows),
        "target_row_count": len(target_rows),
        "source_body_rows_found_in_target": len(source_body_set & target_body_set),
        "source_body_occurrences_found_in_target": source_occurrences_found,
        "source_body_occurrences_total": len(source_body),
        "source_page_region": source_page_region,
        "target_page_region": target_page_region,
        "source_page_region_has_content": source_page_region.get("has_content"),
        "repeated_source_body_rows": repeated_source_rows,
        "repeated_target_body_rows": repeated_target_rows,
        "missing_source_body_rows": missing_source_rows,
        "target_only_body_rows": target_only_rows,
        "source_is_exact_row_subset": source_is_subset,
        "recommended_primary_candidate_id": recommended,
        "suggested_next_action_not_scientific_approval": action,
    }


def _display_row(row):
    return " | ".join(row)


def _group(source, target, relationship):
    ids = sorted([source["table_candidate_id"], target["table_candidate_id"]])
    group_id = "TF-" + hashlib.sha256(":".join(ids).encode("utf-8")).hexdigest()[:20]
    comparison = _comparison(source, target, relationship)
    payload = {
        "schema": SCHEMA,
        "group_id": group_id,
        "candidate_id": source["candidate_id"],
        "table_number": source.get("table_number"),
        "relationship": relationship,
        "members": [_member(source, "source_fragment"), _member(target, "target_fragment")],
        "comparison": comparison,
        "notice": (
            "Fragment rows and source pages are review evidence only. "
            "No merge is applied to the parser candidates."
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    payload["comparison_hash"] = hashlib.sha256(encoded).hexdigest()
    return payload


def build(dataset):
    by_id = {item["table_candidate_id"]: item for item in dataset.get("candidates") or []}
    groups = {}
    unresolved = []
    for candidate in dataset.get("candidates") or []:
        relationships = candidate.get("docling", {}).get("fragment_relationships") or []
        for relationship in relationships:
            target_id = relationship.get("target_candidate_id")
            if target_id == candidate["table_candidate_id"]:
                raise ValueError("A table fragment cannot reference itself.")
            target = by_id.get(target_id)
            if target is None:
                unresolved.append({
                    "source_candidate_id": candidate["table_candidate_id"],
                    "target_candidate_id": target_id,
                    "relationship": relationship,
                })
                continue
            built = _group(candidate, target, relationship)
            existing = groups.get(built["group_id"])
            if existing and existing["comparison_hash"] != built["comparison_hash"]:
                raise ValueError("Conflicting fragment relationships for one group.")
            groups[built["group_id"]] = built
    ordered = sorted(groups.values(), key=lambda item: (item["candidate_id"], item["group_id"]))
    return {
        "schema": SCHEMA,
        "groups": ordered,
        "unresolved_relationships": unresolved,
        "summary": {
            "groups": len(ordered),
            "exact_subset_groups": sum(
                item["comparison"]["source_is_exact_row_subset"] for item in ordered
            ),
            "unresolved_relationships": len(unresolved),
        },
        "notice": "Fragment relationships require explicit review; they are not merged automatically.",
    }


def summary(dataset, review_root):
    review_root = Path(review_root)
    groups = []
    for group in dataset.get("groups") or []:
        groups.append({
            **group,
            "review": load_review(review_root, group["group_id"]),
        })
    return {
        "schema": "tifigure-table-fragment-review-list/1",
        "summary": {
            **dataset["summary"],
            "reviewed_groups": sum(bool(group["review"]) for group in groups),
        },
        "groups": groups,
        "unresolved_relationships": dataset.get("unresolved_relationships") or [],
        "notice": dataset["notice"],
    }


def find(groups, group_id):
    if not GROUP_ID.fullmatch(str(group_id)):
        raise ValueError("Invalid fragment group ID.")
    found = [item for item in groups.get("groups") or [] if item["group_id"] == group_id]
    if len(found) != 1:
        raise ValueError("Unknown fragment group.")
    return found[0]


def candidate_group(groups, table_candidate_id):
    found = [
        item for item in groups.get("groups") or []
        if any(member["table_candidate_id"] == table_candidate_id for member in item["members"])
    ]
    if len(found) > 1:
        raise ValueError("Candidate belongs to more than one fragment group.")
    return found[0] if found else None


def _path(root, group_id):
    if not GROUP_ID.fullmatch(str(group_id)):
        raise ValueError("Invalid fragment group ID.")
    return Path(root) / f"{group_id}.json"


def load_review(root, group_id):
    path = _path(root, group_id)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != REVIEW_SCHEMA:
        raise ValueError("Unsupported fragment review artifact.")
    return payload.get("current")


def record(root, group, request):
    if request.expected_comparison_hash != group["comparison_hash"]:
        raise ValueError("Fragment comparison changed; refresh before recording a decision.")
    with REVIEW_LOCK:
        path = _path(root, group["group_id"])
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            current = payload.get("current") or {}
            if current.get("comparison_hash") != group["comparison_hash"]:
                raise ValueError("Fragment comparison changed; a new review history is required.")
        else:
            payload = {
                "schema": REVIEW_SCHEMA,
                "group_id": group["group_id"],
                "history": [],
            }
        entry = {
            "review_id": str(uuid4()),
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "comparison_hash": group["comparison_hash"],
            "decision": request.decision,
            "note": request.note,
            "scope": "fragment_parser_review_not_scientific_value_approval",
        }
        payload["history"].append(entry)
        payload["current"] = entry
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
        return entry
