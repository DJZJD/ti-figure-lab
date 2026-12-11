"""Export page text with preserved column spacing for local table review."""
import argparse
import json
from pathlib import Path

import pdfplumber


CODES = ("C01", "C05", "C09", "C10", "C11", "C12", "C13", "C14")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    summary = []
    for code in CODES:
        pdf = args.root / code / "organized" / f"{code}_paper.pdf"
        if not pdf.is_file():
            continue
        pages = []
        with pdfplumber.open(pdf) as document:
            for index, page in enumerate(document.pages, start=1):
                pages.append({
                    "page": index,
                    "layout_text": page.extract_text(
                        layout=True,
                        x_density=7,
                        y_density=13,
                    ) or "",
                })
        target = args.output / f"{code}_layout_pages.json"
        target.write_text(
            json.dumps({
                "schema": "tifigure-layout-text/1",
                "candidate_id": code,
                "pdf": str(pdf),
                "pages": pages,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        full_text = args.output / f"{code}_layout.txt"
        full_text.write_text(
            "\n\n".join(
                f"=== PAGE {page['page']} ===\n{page['layout_text']}"
                for page in pages
            ),
            encoding="utf-8",
        )
        summary.append({
            "candidate_id": code,
            "pages": len(pages),
            "layout_json": str(target),
            "layout_text": str(full_text),
        })
        print(json.dumps(summary[-1], ensure_ascii=False))


if __name__ == "__main__":
    main()
