"""Compare parser table candidates and persist explicit review decisions."""
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import table_candidate_audit


SCHEMA = "tifigure-table-source-comparison/1"
REVIEW_SCHEMA = "tifigure-table-candidate-review/1"
RENDER_SCHEMA = "tifigure-table-candidate-render/3"
NUMBER = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:[.,]\d+)?")
CANDIDATE_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")
REVIEW_LOCK = threading.Lock()


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_comparison_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: str = Field(pattern=r"^(docling_preferred|pdfplumber_preferred|manual_extraction_required|reject_candidate)$")
    note: str = Field(min_length=3, max_length=2000)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _tokens(value, minimum=4):
    ignored = {"table", "with", "from", "that", "this", "samples", "sample", "different"}
    return {
        token for token in _normalized(value).split()
        if len(token) >= minimum and token not in ignored and not token.isdigit()
    }


def _numbers(value):
    return {
        match.group(0).replace(",", ".")
        for match in NUMBER.finditer(str(value or ""))
    }


def _rows_text(rows):
    return "\n".join(" | ".join(str(cell) for cell in row) for row in rows or [])


def _jaccard(left, right):
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _number_hits(table_number, text):
    if table_number is None:
        return False
    return bool(re.search(
        rf"\bTABLE\s*{int(table_number)}(?:\b|[.:|\-])",
        str(text or ""),
        re.IGNORECASE,
    ))


def _candidate(candidate_id, source_pdf, candidate, baseline_by_page):
    rows = candidate.get("rows") or []
    text = _rows_text(rows)
    caption = str(candidate.get("caption") or "")
    caption_tokens = _tokens(caption)
    numeric_tokens = _numbers(text)
    page = candidate.get("page")
    baseline_candidates = []
    for baseline in baseline_by_page.get(page, []):
        baseline_text = _rows_text(baseline.get("rows") or [])
        baseline_numbers = _numbers(baseline_text)
        number_hit = _number_hits(candidate.get("table_number"), baseline_text)
        caption_overlap = _jaccard(caption_tokens, _tokens(baseline_text))
        numeric_overlap = _jaccard(numeric_tokens, baseline_numbers)
        score = (
            (0.45 if number_hit else 0.0)
            + 0.35 * caption_overlap
            + 0.20 * numeric_overlap
        )
        baseline_candidates.append({
            "table_candidate_id": baseline.get("table_candidate_id"),
            "page": baseline.get("page"),
            "row_count": len(baseline.get("rows") or []),
            "column_count": baseline.get("column_count"),
            "rows": baseline.get("rows") or [],
            "integrity_flags": baseline.get("integrity_flags") or [],
            "match": {
                "table_number_in_rows": number_hit,
                "caption_token_jaccard": round(caption_overlap, 6),
                "numeric_token_jaccard": round(numeric_overlap, 6),
                "rank_score_not_accuracy": round(score, 6),
            },
        })
    baseline_candidates.sort(
        key=lambda item: item["match"]["rank_score_not_accuracy"], reverse=True
    )
    if candidate.get("merge_role") == "pdfplumber_fallback_docling_miss":
        relation = "docling_miss_pdfplumber_fallback"
    elif not baseline_candidates:
        relation = "docling_only_no_same_page_baseline"
    elif any(
        item["table_candidate_id"] == candidate.get("table_candidate_id")
        for item in baseline_candidates
    ):
        relation = "same_registered_pdfplumber_candidate"
    else:
        relation = "same_page_candidates_need_review"
    comparison = {
        "schema": SCHEMA,
        "candidate_id": candidate_id,
        "pdf": source_pdf,
        "table_candidate_id": candidate.get("table_candidate_id"),
        "page": page,
        "table_number": candidate.get("table_number"),
        "caption": candidate.get("caption"),
        "row_count": candidate.get("row_count"),
        "column_count": candidate.get("column_count"),
        "integrity_flags": candidate.get("integrity_flags") or [],
        "relation": relation,
        "docling": {
            "table_candidate_id": candidate.get("table_candidate_id"),
            "extraction_method": candidate.get("extraction_method"),
            "page_bbox": candidate.get("page_bbox"),
            "caption_bbox": candidate.get("caption_bbox"),
            "row_count": candidate.get("row_count"),
            "column_count": candidate.get("column_count"),
            "rows": rows,
            "cells": candidate.get("cells") or [],
            "fragment_relationships": candidate.get("fragment_relationships") or [],
        },
        "pdfplumber_candidates": baseline_candidates,
        "notice": (
            "Parser candidates and ranked page matches are review aids only. "
            "No row, cell, unit or scientific value is approved by this comparison."
        ),
    }
    payload = json.dumps(comparison, sort_keys=True, ensure_ascii=False).encode("utf-8")
    comparison["comparison_hash"] = hashlib.sha256(payload).hexdigest()
    comparison["audit"] = table_candidate_audit.candidate_audit(candidate)
    return comparison


def build(root, baseline_root):
    """Load normalized candidates without modifying parser artifacts."""
    root = Path(root)
    baseline_root = Path(baseline_root)
    if not root.is_dir():
        raise ValueError(f"Table candidate directory does not exist: {root}")
    candidates = []
    seen = set()
    scanned_papers = set()
    for path in sorted(root.glob("*_tables.json")):
        payload = _read_json(path)
        candidate_id = str(payload.get("candidate_id") or path.stem.removesuffix("_tables"))
        scanned_papers.add(candidate_id)
        baseline_path = baseline_root / path.name
        baseline = _read_json(baseline_path) if baseline_path.is_file() else {"tables": []}
        baseline_by_page = {}
        for item in baseline.get("tables") or []:
            baseline_by_page.setdefault(item.get("page"), []).append(item)
        for item in payload.get("tables") or []:
            table_id = str(item.get("table_candidate_id") or "")
            if not CANDIDATE_ID.fullmatch(table_id) or table_id in seen:
                raise ValueError(f"Invalid or duplicate table candidate ID: {table_id!r}")
            seen.add(table_id)
            candidates.append(_candidate(candidate_id, payload.get("pdf"), item, baseline_by_page))
    candidates.sort(key=lambda item: (item["candidate_id"], item["page"], item["table_number"] or 0, item["table_candidate_id"]))
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_root": str(root),
        "baseline_root": str(baseline_root),
        "candidates": candidates,
        "summary": {
            "papers": len(scanned_papers),
            "papers_with_candidates": len({item["candidate_id"] for item in candidates}),
            "tables": len(candidates),
            "with_same_page_baseline": sum(bool(item["pdfplumber_candidates"]) for item in candidates),
            "integrity_flagged": sum(bool(item["integrity_flags"]) for item in candidates),
        },
        "notice": "Candidate review does not certify table completeness, units, sample binding or scientific validity.",
    }


def summary(dataset, review_root):
    review_root = Path(review_root)
    rows = []
    for item in dataset["candidates"]:
        stored = load_review(review_root, item["table_candidate_id"])
        rows.append({
            "candidate_id": item["candidate_id"],
            "table_candidate_id": item["table_candidate_id"],
            "page": item["page"],
            "table_number": item["table_number"],
            "caption": item["caption"],
            "row_count": item["row_count"],
            "column_count": item["column_count"],
            "relation": item["relation"],
            "integrity_flags": item["integrity_flags"],
            "risk_level": item["audit"]["risk_level"],
            "issue_codes": sorted({
                issue["code"] for issue in item["audit"]["issues"]
            }),
            "comparison_hash": item["comparison_hash"],
            "review": stored,
        })
    return {
        "schema": "tifigure-table-candidate-review-list/1",
        "summary": {
            **dataset["summary"],
            "reviewed": sum(bool(item["review"]) for item in rows),
            "risk_candidates": sum(item["risk_level"] != "low" for item in rows),
            "high_risk": sum(item["risk_level"] == "high" for item in rows),
            "medium_risk": sum(item["risk_level"] == "medium" for item in rows),
        },
        "items": rows,
        "notice": dataset["notice"],
    }


def find(dataset, table_candidate_id):
    found = [
        item for item in dataset["candidates"]
        if item["table_candidate_id"] == table_candidate_id
    ]
    if len(found) != 1:
        raise ValueError("Unknown table candidate.")
    return found[0]


def _review_path(root, table_candidate_id):
    if not CANDIDATE_ID.fullmatch(table_candidate_id):
        raise ValueError("Invalid table candidate ID.")
    return Path(root) / f"{table_candidate_id}.json"


def load_review(root, table_candidate_id):
    path = _review_path(root, table_candidate_id)
    if not path.is_file():
        return None
    payload = _read_json(path)
    if payload.get("schema") != REVIEW_SCHEMA:
        raise ValueError("Unsupported table review artifact.")
    return payload.get("current")


def record(root, comparison, request):
    if request.expected_comparison_hash != comparison["comparison_hash"]:
        raise ValueError("Candidate comparison changed; refresh before recording a decision.")
    with REVIEW_LOCK:
        path = _review_path(root, comparison["table_candidate_id"])
        if path.is_file():
            payload = _read_json(path)
            if payload.get("schema") != REVIEW_SCHEMA:
                raise ValueError("Unsupported table review artifact.")
            current = payload.get("current") or {}
            if current.get("comparison_hash") != comparison["comparison_hash"]:
                raise ValueError("Candidate comparison changed; a new review history is required.")
        else:
            payload = {
                "schema": REVIEW_SCHEMA,
                "table_candidate_id": comparison["table_candidate_id"],
                "history": [],
            }
        entry = {
            "review_id": str(uuid4()),
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "comparison_hash": comparison["comparison_hash"],
            "decision": request.decision,
            "note": request.note,
            "scope": "parser_candidate_review_not_scientific_value_approval",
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


def _bbox_rectangle(bbox, page_height, scale):
    """Convert a Docling bbox to a top-left PIL rectangle."""
    if not isinstance(bbox, dict):
        return None
    try:
        left = float(bbox["l"]) * scale
        right = float(bbox["r"]) * scale
        top = float(bbox["t"])
        bottom = float(bbox["b"])
    except (KeyError, TypeError, ValueError):
        return None
    if str(bbox.get("coord_origin") or "BOTTOMLEFT").upper() == "TOPLEFT":
        first_y = top * scale
        second_y = bottom * scale
    else:
        first_y = (page_height - top) * scale
        second_y = (page_height - bottom) * scale
    return (
        min(left, right), min(first_y, second_y),
        max(left, right), max(first_y, second_y),
    )


def page_png(
    candidate,
    source_root,
    page_number,
    cache_root,
    scale=2.0,
    full=False,
    cell_bbox=None,
):
    """Render a source page with candidate bboxes as review evidence."""
    import io

    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw

    source = Path(candidate.get("pdf") or "")
    if not source.is_file():
        raise ValueError("Candidate source PDF is unavailable.")
    allowed = Path(source_root).resolve()
    source = source.resolve()
    if not source.is_relative_to(allowed):
        raise ValueError("Candidate source PDF is outside the configured paper root.")
    page_number = int(page_number)
    if page_number < 1:
        raise ValueError("Page number must be positive.")
    flagged_bboxes = {}
    for issue in candidate.get("audit", {}).get("issues") or []:
        bbox = issue.get("source_bbox")
        if isinstance(bbox, dict):
            identity = tuple(sorted((key, str(value)) for key, value in bbox.items()))
            flagged_bboxes[identity] = bbox
    audit_signature = json.dumps(
        sorted(flagged_bboxes), ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    key = hashlib.sha256(
        RENDER_SCHEMA.encode("ascii")
        + source.read_bytes()
        + candidate["table_candidate_id"].encode("utf-8")
        + candidate["comparison_hash"].encode("ascii")
        + audit_signature
        + json.dumps(cell_bbox, sort_keys=True, ensure_ascii=False).encode("utf-8")
        + f":{page_number}:{scale}:{int(full)}".encode("ascii")
    ).hexdigest()
    cache = Path(cache_root) / f"{key}.png"
    if cache.is_file():
        return cache.read_bytes()
    with pdfium.PdfDocument(str(source)) as document:
        if page_number > len(document):
            raise ValueError("Page number is outside the source PDF.")
        page = document[page_number - 1]
        try:
            width, height = page.get_width(), page.get_height()
            bitmap = page.render(scale=scale)
            try:
                image = bitmap.to_pil().convert("RGB")
                if page_number == candidate.get("page"):
                    draw = ImageDraw.Draw(image)
                    crop_boxes = []
                    if cell_bbox:
                        geometries = ((cell_bbox, "#15826f", 5),)
                    else:
                        geometries = (
                            (candidate.get("docling", {}).get("page_bbox"), "#c23b32", 5),
                            (candidate.get("docling", {}).get("caption_bbox"), "#db8b19", 4),
                        )
                        geometries += tuple(
                            (bbox, "#a43f86", 3) for bbox in flagged_bboxes.values()
                        )
                    for bbox, color, line_width in geometries:
                        rectangle = _bbox_rectangle(bbox, height, scale)
                        if rectangle is None:
                            continue
                        draw.rectangle(rectangle, outline=color, width=line_width)
                        crop_boxes.append(rectangle)
                    if crop_boxes and not full:
                        padding = 10 * scale if cell_bbox else 28 * scale
                        left = min(box[0] for box in crop_boxes) - padding
                        top = min(box[1] for box in crop_boxes) - padding
                        right = max(box[2] for box in crop_boxes) + padding
                        bottom = max(box[3] for box in crop_boxes) + padding
                        if candidate.get("docling", {}).get("page_bbox") is None:
                            bottom = max(bottom, top + 0.32 * height * scale)
                        box = (
                            max(0, int(left)), max(0, int(top)),
                            min(image.width, int(right)), min(image.height, int(bottom)),
                        )
                        if box[2] > box[0] and box[3] > box[1]:
                            image = image.crop(box)
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", optimize=True)
            finally:
                bitmap.close()
        finally:
            page.close()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(buffer.getvalue())
    return buffer.getvalue()
