"""Extract local PDF table candidates from organized holdout papers."""
import argparse
import csv
import json
from pathlib import Path

import pdfplumber


CODES = ("C01", "C05", "C09", "C10", "C11", "C12", "C13", "C14")


def normalized_rows(table):
    rows = []
    for row in table or []:
        values = [
            " ".join(str(cell).split()) if cell is not None else ""
            for cell in row
        ]
        if any(values):
            rows.append(values)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    summaries = []
    for code in CODES:
        pdf = args.root / code / "organized" / f"{code}_paper.pdf"
        if not pdf.is_file():
            continue
        candidates = []
        with pdfplumber.open(pdf) as document:
            for page_number, page in enumerate(document.pages, start=1):
                found = [
                    ("line_ruled", table)
                    for table in (page.extract_tables() or [])
                ]
                if not found:
                    text_tables = page.extract_tables(table_settings={
                        "vertical_strategy": "text",
                        "horizontal_strategy": "text",
                        "text_x_tolerance": 2,
                        "text_y_tolerance": 3,
                        "intersection_tolerance": 4,
                    }) or []
                    found = [
                        ("text_geometry", table)
                        for table in text_tables
                    ]
                for index, (method, table) in enumerate(found, start=1):
                    rows = normalized_rows(table)
                    columns = max((len(row) for row in rows), default=0)
                    if len(rows) < 3 or columns < 2:
                        continue
                    candidates.append({
                        "table_candidate_id": f"{code}-P{page_number:03}-T{index:02}",
                        "page": page_number,
                        "table_index": index,
                        "row_count": len(rows),
                        "column_count": columns,
                        "extraction_method": method,
                        "rows": rows,
                        "review_status": "candidate_not_scientific_record",
                    })
        target = args.output / f"{code}_tables.json"
        target.write_text(
            json.dumps({
                "schema": "tifigure-local-table-candidates/1",
                "candidate_id": code,
                "pdf": str(pdf),
                "tables": candidates,
                "notice": (
                    "Raw pdfplumber table candidates. Header, units, merged cells "
                    "and row semantics require human review."
                ),
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        summaries.append({
            "candidate_id": code,
            "tables": len(candidates),
            "pages_with_tables": len({table["page"] for table in candidates}),
            "largest_rows": max((table["row_count"] for table in candidates), default=0),
            "output": str(target),
        })
        print(json.dumps(summaries[-1], ensure_ascii=False))
    with (args.output / "table-index.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)


if __name__ == "__main__":
    main()
