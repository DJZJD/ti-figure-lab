"""Conservative structural and glyph-risk pre-review for table candidates."""
import csv
import json
import re
from collections import Counter
from pathlib import Path


SCHEMA = "tifigure-table-candidate-audit/1"
BAD_GLYPH = re.compile(r"[\ufffd\x01]")
GLYPH_CODES = {
    "degree_symbol",
    "plus_minus_symbol",
    "middle_dot",
    "ff_ligature",
    "unknown_character",
}
UNIT_CANDIDATES = {
    "MPa": re.compile(r"\bMPa\b", re.IGNORECASE),
    "GPa": re.compile(r"\bGPa\b", re.IGNORECASE),
    "percent": re.compile(r"(?:\bPct\b|%)", re.IGNORECASE),
    "nm": re.compile(r"\bnm\b", re.IGNORECASE),
    "um": re.compile(r"(?:\b[\u03bc\u00b5]m\b|\bum\b)", re.IGNORECASE),
    "degree_C": re.compile(r"(?:\u00b0|\u25e6|\ufffd)\s*C\b", re.IGNORECASE),
    "hour": re.compile(r"\bh\b", re.IGNORECASE),
    "minute": re.compile(r"\bmin\b", re.IGNORECASE),
    "J_per_cm2": re.compile(r"J\s*/\s*cm\s*\^?\s*2", re.IGNORECASE),
    "MPa_m_half": re.compile(
        r"MPa\s*(?:[\u00b7.]|\ufffd)\s*m\s*\^?\s*(?:1/2|0?\.5)",
        re.IGNORECASE,
    ),
}


def _row_widths(rows):
    return {len(row) for row in rows or []}


def _cell_lookup(candidate):
    lookup = {}
    for cell in candidate.get("cells") or []:
        row = cell.get("start_row_offset_idx")
        column = cell.get("start_col_offset_idx")
        if isinstance(row, int) and isinstance(column, int):
            lookup[(row, column)] = cell
    return lookup


def _glyph_suggestion(raw, position):
    left = raw[:position]
    right = raw[position + 1:]
    if re.search(r"\d\s*$", left) and re.match(r"\s*C\b", right, re.IGNORECASE):
        return "\u00b0", "degree_symbol"
    if re.search(r"\d(?:[.,]\d+)?\s*$", left) and re.match(r"\s*[+\-\u2212]?\s*\d", right):
        return "\u00b1", "plus_minus_symbol"
    if re.search(r"MPa\s*$", left, re.IGNORECASE) and re.match(r"\s*m\b", right, re.IGNORECASE):
        return "\u00b7", "middle_dot"
    if re.search(r"di$", left, re.IGNORECASE) and right.casefold().startswith("erent"):
        return "ff", "ff_ligature"
    return None, "unknown_character"


def _glyph_repair(raw, row, column, cell):
    matches = list(BAD_GLYPH.finditer(raw))
    if not matches:
        return []
    repairs = []
    for match in matches:
        replacement, kind = _glyph_suggestion(raw, match.start())
        repairs.append((match, replacement, kind))

    all_resolved = all(replacement is not None for _, replacement, _ in repairs)
    suggested = None
    if all_resolved:
        parts = []
        cursor = 0
        for match, replacement, _ in repairs:
            parts.append(raw[cursor:match.start()])
            parts.append(replacement)
            cursor = match.end()
        parts.append(raw[cursor:])
        suggested = "".join(parts)

    issues = []
    for match, replacement, kind in repairs:
        position = match.start()
        issues.append({
            "code": kind,
            "severity": "medium" if replacement is not None else "high",
            "row": row,
            "column": column,
            "character_offset": position,
            "bad_character_codepoint": f"U+{ord(match.group(0)):04X}",
            "raw_text": raw,
            "context": raw[max(0, position - 18):position + 19],
            "suggested_character": replacement,
            "suggested_text": suggested,
            "source_bbox": cell.get("bbox") if isinstance(cell, dict) else None,
            "auto_applied": False,
            "requires_source_review": True,
        })
    return issues


def _prose_rows(rows):
    output = []
    for index, row in enumerate(rows or []):
        text = " | ".join(str(cell) for cell in row)
        words = re.findall(r"[A-Za-z]{2,}", text)
        numbers = re.findall(r"[-+]?\d+(?:[.,]\d+)?", text)
        sentence_like = (
            len(text) >= 180
            or len(words) >= 8
            or (len(words) >= 6 and text.count(".") >= 1)
        )
        if sentence_like and len(words) > len(numbers):
            output.append({
                "row": index,
                "characters": len(text),
                "word_tokens": len(words),
                "numeric_tokens": len(numbers),
            })
    return output


def _column_units(rows):
    output = {}
    if not rows:
        return output
    for column in range(max(_row_widths(rows), default=0)):
        values = [str(row[column]) for row in rows if column < len(row)]
        units = sorted({
            unit for unit, pattern in UNIT_CANDIDATES.items()
            if any(pattern.search(value) for value in values)
        })
        output[str(column)] = {
            "unit_candidates": units,
            "header_examples": [value for value in values[:3] if value][:3],
        }
    return output


def _base_issue(code, severity, context, row=None, column=None, raw_text=None):
    return {
        "code": code,
        "severity": severity,
        "row": row,
        "column": column,
        "raw_text": raw_text,
        "context": context,
        "suggested_character": None,
        "suggested_text": None,
        "source_bbox": None,
        "auto_applied": False,
        "requires_source_review": True,
    }


def candidate_audit(candidate):
    rows = candidate.get("rows") or []
    flags = list(candidate.get("integrity_flags") or [])
    lookup = _cell_lookup(candidate)
    issues = []
    for row_index, row in enumerate(rows):
        for column_index, raw_value in enumerate(row):
            raw = str(raw_value)
            if BAD_GLYPH.search(raw):
                for issue in _glyph_repair(
                    raw, row_index, column_index, lookup.get((row_index, column_index))
                ):
                    issue["page"] = candidate.get("page")
                    issues.append(issue)

    widths = _row_widths(rows)
    if len(widths) > 1:
        issues.append(_base_issue(
            "variable_row_width",
            "medium",
            f"row widths: {sorted(widths)}",
        ))

    prose = _prose_rows(rows)
    if candidate.get("merge_role") == "pdfplumber_fallback_docling_miss" and prose:
        issue = _base_issue(
            "fallback_contains_prose_rows",
            "high",
            json.dumps(prose, ensure_ascii=False),
        )
        issue["page"] = candidate.get("page")
        issue["affected_rows"] = [item["row"] for item in prose]
        issues.append(issue)

    relationships = candidate.get("fragment_relationships") or []
    if relationships or "same_table_number_multiple_pages" in flags:
        issue = _base_issue(
            "cross_page_fragment",
            "medium",
            json.dumps(relationships, ensure_ascii=False),
        )
        issue["page"] = candidate.get("page")
        issues.append(issue)

    severities = Counter(issue["severity"] for issue in issues)
    if severities["high"]:
        risk_level = "high"
    elif severities["medium"]:
        risk_level = "medium"
    else:
        risk_level = "low"
    if candidate.get("merge_role") == "pdfplumber_fallback_docling_miss":
        suggested_action = "manual_extraction_required"
    elif relationships or "same_table_number_multiple_pages" in flags:
        suggested_action = "review_fragments_before_preference"
    elif issues:
        suggested_action = "review_source_cells_before_preference"
    else:
        suggested_action = "routine_parser_comparison"
    return {
        "risk_level": risk_level,
        "issue_counts": dict(severities),
        "issues": issues,
        "column_units": _column_units(rows),
        "prose_rows": prose,
        "suggested_next_action_not_scientific_approval": suggested_action,
        "glyph_repairs_applied": 0,
    }


def build(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Table candidate directory does not exist: {root}")
    candidates = []
    for path in sorted(root.glob("*_tables.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for candidate in payload.get("tables") or []:
            audit = candidate_audit(candidate)
            candidates.append({
                "paper": payload.get("candidate_id"),
                "table_candidate_id": candidate.get("table_candidate_id"),
                "page": candidate.get("page"),
                "table_number": candidate.get("table_number"),
                "caption": candidate.get("caption"),
                "row_count": candidate.get("row_count"),
                "column_count": candidate.get("column_count"),
                **audit,
            })
    issues = [issue for item in candidates for issue in item["issues"]]
    return {
        "schema": SCHEMA,
        "candidates": candidates,
        "summary": {
            "candidates": len(candidates),
            "candidates_with_findings": sum(bool(item["issues"]) for item in candidates),
            "high_risk": sum(item["risk_level"] == "high" for item in candidates),
            "medium_risk": sum(item["risk_level"] == "medium" for item in candidates),
            "low_risk": sum(item["risk_level"] == "low" for item in candidates),
            "issues": len(issues),
            "glyph_issues": sum(issue["code"] in GLYPH_CODES for issue in issues),
            "structural_issues": sum(issue["code"] not in GLYPH_CODES for issue in issues),
        },
        "notice": (
            "Pre-review findings and glyph suggestions do not replace source inspection "
            "or scientific approval."
        ),
    }


def _write_csv(path, rows, fieldnames):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write(payload, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    candidate_rows = []
    issue_rows = []
    for item in payload["candidates"]:
        action = item["suggested_next_action_not_scientific_approval"]
        candidate_rows.append({
            "paper": item["paper"],
            "table_candidate_id": item["table_candidate_id"],
            "page": item["page"],
            "table_number": item["table_number"],
            "risk_level": item["risk_level"],
            "suggested_next_action": action,
            "issue_codes": ",".join(sorted({issue["code"] for issue in item["issues"]})),
            "caption": item["caption"],
        })
        for issue in item["issues"]:
            issue_rows.append({
                "paper": item["paper"],
                "table_candidate_id": item["table_candidate_id"],
                "page": issue.get("page", item["page"]),
                "risk_level": item["risk_level"],
                "issue_code": issue["code"],
                "severity": issue["severity"],
                "row": issue["row"],
                "column": issue["column"],
                "raw_text": issue["raw_text"],
                "context": issue["context"],
                "suggested_character": issue["suggested_character"],
                "suggested_text": issue["suggested_text"],
                "auto_applied": issue["auto_applied"],
                "requires_source_review": issue["requires_source_review"],
                "suggested_next_action": action,
            })
    candidate_fields = [
        "paper", "table_candidate_id", "page", "table_number", "risk_level",
        "suggested_next_action", "issue_codes", "caption",
    ]
    issue_fields = [
        "paper", "table_candidate_id", "page", "risk_level", "issue_code",
        "severity", "row", "column", "raw_text", "context",
        "suggested_character", "suggested_text", "auto_applied",
        "requires_source_review", "suggested_next_action",
    ]
    _write_csv(output / "summary.csv", candidate_rows, candidate_fields)
    _write_csv(output / "issues.csv", issue_rows, issue_fields)
    return output
