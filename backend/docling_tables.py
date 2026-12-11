"""Normalize Docling table objects into reviewable local candidates.

Docling is an optional isolated parser. This module does not invoke it and
does not treat table structure as scientific validation. It preserves every
relevant table and marks uncertain captions, glyphs and cross-page fragments.
"""
import json
import re
from collections import defaultdict


SCHEMA = "tifigure-local-table-candidates/2"
TABLE_CAPTION = re.compile(
    r"(?i:(?:IN)?TABLE)\s*([0-9]+)\s*(?:[.:|\-]|\s(?=[A-Z\u00c0-\u024f])|$)",
)
SENTENCE_STARTS = {
    "a", "an", "all", "as", "at", "during", "for", "from", "in",
    "it", "more", "samples", "the", "these", "this", "those", "where",
}


def _prov(item):
    values = item.get("prov") if isinstance(item, dict) else None
    if isinstance(values, list) and values and isinstance(values[0], dict):
        return values[0]
    return {}


def item_page(item):
    page = _prov(item).get("page_no")
    return page if isinstance(page, int) else None


def item_bbox(item):
    bbox = _prov(item).get("bbox")
    if not isinstance(bbox, dict):
        return None
    required = ("l", "t", "r", "b")
    if not all(isinstance(bbox.get(key), (int, float)) for key in required):
        return None
    return {key: float(bbox[key]) for key in required}


def _normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _cell_text(cell):
    if isinstance(cell, str):
        return cell
    if not isinstance(cell, dict):
        return ""
    for key in ("text", "content", "value"):
        if cell.get(key):
            return str(cell[key])
    return ""


def table_to_rows(table):
    data = table.get("data") if isinstance(table, dict) else None
    if not isinstance(data, dict):
        return []
    grid = data.get("grid")
    if isinstance(grid, list):
        rows = []
        for row in grid:
            if isinstance(row, list):
                values = [_cell_text(cell) for cell in row]
                if any(values):
                    rows.append(values)
        if rows:
            return rows
    cells = data.get("table_cells")
    if isinstance(cells, list):
        indexed = defaultdict(dict)
        for cell in cells:
            if not isinstance(cell, dict):
                continue
            row = cell.get("start_row_offset_idx", cell.get("row"))
            column = cell.get("start_col_offset_idx", cell.get("col"))
            if isinstance(row, int) and isinstance(column, int):
                indexed[row][column] = _cell_text(cell)
        return [
            [indexed[row].get(column, "") for column in range(max(indexed[row]) + 1)]
            for row in sorted(indexed)
        ]
    return []


def table_cells(table):
    data = table.get("data") if isinstance(table, dict) else None
    cells = data.get("table_cells") if isinstance(data, dict) else None
    if not isinstance(cells, list):
        return []
    output = []
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        output.append({
            key: cell[key]
            for key in (
                "text", "row_span", "col_span", "start_row_offset_idx",
                "end_row_offset_idx", "start_col_offset_idx",
                "end_col_offset_idx", "column_header", "row_header",
                "row_section", "bbox",
            )
            if key in cell
        })
    return output


def caption_candidates(document):
    """Find explicit table captions, including ones merged into body text."""
    output = []
    for index, text in enumerate(document.get("texts") or []):
        if not isinstance(text, dict):
            continue
        value = str(text.get("text") or text.get("orig") or "")
        matches = list(TABLE_CAPTION.finditer(value))
        if not matches:
            continue
        label = text.get("label")
        for match in matches:
            title_start = match.start()
            if value[title_start:title_start + 2].casefold() == "in":
                title_start += 2
            following = value[match.end():match.end() + 260].strip()
            following_words = _normalized(following).split()
            title_like = (
                label == "caption"
                or (
                    len(following_words) >= 5
                    and following_words[0] not in SENTENCE_STARTS
                )
            )
            if not title_like:
                continue
            if len(value) > 420:
                left = max(0, title_start - 10)
                right = min(len(value), match.start() + 260)
                caption_text = " ".join(value[left:right].split())
            else:
                caption_text = " ".join(value.split())
            output.append({
                "table_number": int(match.group(1)),
                "text": caption_text,
                "title_text": " ".join(value[title_start:min(len(value), title_start + 360)].split()),
                "text_ref": text.get("self_ref") or f"#/texts/{index}",
                "label": label,
                "page": item_page(text),
                "bbox": item_bbox(text),
                "priority": 0 if label == "caption" else 1,
            })
    return output


def _vertical_gap(first, second):
    if not first or not second:
        return float("inf")
    if first["b"] > second["t"]:
        return first["b"] - second["t"]
    if second["b"] > first["t"]:
        return second["b"] - first["t"]
    return 0.0


def _caption_distance(caption, table):
    table_bbox = item_bbox(table)
    gap = _vertical_gap(caption.get("bbox"), table_bbox)
    if not caption.get("bbox") or not table_bbox:
        return float("inf")
    caption_y = (caption["bbox"]["t"] + caption["bbox"]["b"]) / 2
    table_y = (table_bbox["t"] + table_bbox["b"]) / 2
    return gap, abs(caption_y - table_y), caption.get("priority", 1)


def associate_captions(document):
    captions = caption_candidates(document)
    assignments = {}
    for table_index, table in enumerate(document.get("tables") or []):
        page = item_page(table)
        same_page = [caption for caption in captions if caption.get("page") == page]
        if not same_page:
            continue
        assignments[table_index] = min(
            same_page,
            key=lambda caption: _caption_distance(caption, table),
        )
    return captions, assignments


def _row_signatures(rows):
    values = set()
    for row in rows:
        normalized = _normalized(" | ".join(str(cell) for cell in row))
        if normalized:
            values.add(normalized)
    return values


def fragment_relationships(candidates):
    by_table = defaultdict(list)
    for candidate in candidates:
        number = candidate.get("table_number")
        if isinstance(number, int):
            by_table[number].append(candidate)
    for number, group in by_table.items():
        if len(group) < 2:
            continue
        signatures = {
            candidate["table_candidate_id"]: _row_signatures(candidate.get("rows") or [])
            for candidate in group
        }
        for candidate in group:
            own_id = candidate["table_candidate_id"]
            own = signatures[own_id]
            for other in group:
                other_id = other["table_candidate_id"]
                if own_id == other_id or not own or not signatures[other_id]:
                    continue
                other_rows = signatures[other_id]
                overlap = len(own & other_rows) / len(own)
                if own <= other_rows and own != other_rows:
                    kind = "row_subset_of"
                elif own == other_rows:
                    kind = "exact_row_duplicate_of"
                elif overlap >= 0.8:
                    kind = "likely_overlapping_fragment_of"
                else:
                    continue
                candidate.setdefault("fragment_relationships", []).append({
                    "type": kind,
                    "target_candidate_id": other_id,
                    "row_overlap": round(overlap, 4),
                })
                candidate.setdefault("integrity_flags", []).append("cross_table_fragment_relationship")
            if candidate.get("fragment_relationships"):
                candidate["fragment_group_id"] = f"table-{number}"
    return candidates


def extract_document(document, candidate_id, pdf_path, mode="fast"):
    captions, assignments = associate_captions(document)
    candidates = []
    page_counts = defaultdict(int)
    number_pages = defaultdict(set)
    tables = document.get("tables") or []
    for index, table in enumerate(tables):
        caption = assignments.get(index)
        if caption and caption.get("table_number") is not None:
            number_pages[caption["table_number"]].add(item_page(table))
    for index, table in enumerate(tables):
        page = item_page(table)
        if page is None:
            continue
        page_counts[page] += 1
        rows = table_to_rows(table)
        caption = assignments.get(index)
        table_number = caption.get("table_number") if caption else None
        flags = []
        if not caption:
            flags.append("table_caption_not_matched")
        if len(rows) < 2:
            flags.append("fewer_than_two_rows")
        if len({len(row) for row in rows}) > 1:
            flags.append("variable_row_width")
        cell_text = "\n".join(str(cell) for row in rows for cell in row)
        if "\ufffd" in cell_text or "\x01" in cell_text:
            flags.append("unrecognized_character")
        if table_number is not None and len(number_pages[table_number]) > 1:
            flags.append("same_table_number_multiple_pages")
        candidate = {
            "table_candidate_id": f"{candidate_id}-D-P{page:03}-T{page_counts[page]:02}",
            "page": page,
            "table_index": page_counts[page],
            "table_number": table_number,
            "row_count": len(rows),
            "column_count": max((len(row) for row in rows), default=0),
            "extraction_method": f"docling_tableformer_{mode}",
            "rows": rows,
            "cells": table_cells(table),
            "page_bbox": item_bbox(table),
            "self_ref": table.get("self_ref"),
            "caption": caption.get("text") if caption else None,
            "caption_ref": caption.get("text_ref") if caption else None,
            "caption_page": caption.get("page") if caption else None,
            "caption_bbox": caption.get("bbox") if caption else None,
            "caption_match_distance": (
                round(_caption_distance(caption, table)[0], 3)
                if caption else None
            ),
            "integrity_flags": flags,
            "review_status": "candidate_not_scientific_record",
        }
        candidates.append(candidate)
    fragment_relationships(candidates)
    assigned_numbers = {
        candidate.get("table_number")
        for candidate in candidates
        if candidate.get("table_number") is not None
    }
    unresolved = [
        caption for caption in captions
        if caption.get("table_number") not in assigned_numbers
    ]
    return {
        "schema": SCHEMA,
        "candidate_id": candidate_id,
        "pdf": str(pdf_path),
        "source_schema": document.get("schema_name", "DoclingDocument"),
        "source_version": document.get("version"),
        "extraction_method": f"docling_tableformer_{mode}",
        "tables": candidates,
        "unresolved_table_captions": unresolved,
        "notice": (
            "Docling table candidates only. Captions, fragments, merged cells, "
            "units and scientific meaning require source and human review."
        ),
    }


def _table_numbers_in_text(text):
    return {
        int(match.group(1))
        for match in re.finditer(r"\bTABLE\s*([0-9]+)", str(text or ""), re.IGNORECASE)
    }


def _caption_tokens(text):
    ignored = {"table", "with", "from", "that", "this", "samples", "different"}
    return {
        token for token in _normalized(text).split()
        if len(token) > 3 and token not in ignored and not token.isdigit()
    }


def merge_pdfplumber_fallback(docling_payload, baseline_payload):
    """Add only baseline candidates that cover captions Docling did not table."""
    output = json.loads(json.dumps(docling_payload))
    unresolved = output.get("unresolved_table_captions") or []
    unresolved_by_page = defaultdict(list)
    for item in unresolved:
        unresolved_by_page[item.get("page")].append(item)
    fallback = []
    for table in (baseline_payload or {}).get("tables") or []:
        rows = table.get("rows") or []
        text = "\n".join(" | ".join(str(cell) for cell in row) for row in rows)
        numbers = _table_numbers_in_text(text)
        page = table.get("page")
        page_captions = unresolved_by_page.get(page) or []
        if not page_captions:
            continue
        number_match = any(
            number in {caption.get("table_number") for caption in page_captions}
            for number in numbers
        )
        baseline_tokens = _caption_tokens(text)
        ranked_captions = sorted(
            (
                (
                    len(_caption_tokens(caption.get("title_text")) & baseline_tokens)
                    / max(1, len(_caption_tokens(caption.get("title_text")))),
                    caption,
                )
                for caption in page_captions
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        title_overlap, best_caption = ranked_captions[0]
        if not number_match and title_overlap < 0.45:
            continue
        caption_match = TABLE_CAPTION.search(text)
        caption_text = None
        if caption_match:
            left = max(0, caption_match.start() - 20)
            right = min(len(text), caption_match.start() + 300)
            caption_text = " ".join(text[left:right].split())
        if not caption_text:
            caption_text = best_caption.get("title_text") or best_caption.get("text")
        item = dict(table)
        item.update({
            "table_number": sorted(numbers)[0] if numbers else best_caption.get("table_number"),
            "caption": caption_text,
            "caption_source": "docling_unresolved_caption",
            "caption_page": best_caption.get("page"),
            "caption_bbox": best_caption.get("bbox"),
            "caption_ref": best_caption.get("text_ref"),
            "merge_role": "pdfplumber_fallback_docling_miss",
            "integrity_flags": list(table.get("integrity_flags") or []) + [
                "docling_missed_table",
                "pdfplumber_fallback_unverified",
            ],
        })
        fallback.append(item)
    covered_captions = 0
    for caption in unresolved:
        covering = [
            item for item in fallback
            if item.get("page") == caption.get("page")
            and item.get("table_number") == caption.get("table_number")
        ]
        if not covering:
            continue
        caption["resolution_status"] = "covered_by_pdfplumber_fallback_unverified"
        caption["fallback_table_candidate_ids"] = [
            item.get("table_candidate_id") for item in covering
        ]
        covered_captions += 1
    output["tables"] = list(output.get("tables") or []) + fallback
    output["merge_summary"] = {
        "docling_tables": len(docling_payload.get("tables") or []),
        "pdfplumber_fallbacks": len(fallback),
        "unresolved_table_captions": len(unresolved),
        "fallback_covered_table_captions": covered_captions,
        "unresolved_after_fallback": len(unresolved) - covered_captions,
    }
    return output
