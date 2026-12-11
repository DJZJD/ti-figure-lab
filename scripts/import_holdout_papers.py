"""Import downloaded holdout PDFs into local Paper extraction without model calls."""
import argparse
import json
from pathlib import Path

import httpx


CODES = ("C01", "C05", "C09", "C10", "C11", "C12", "C13", "C14")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    headers = {"X-TiFigure-Client": "workbench"}
    with httpx.Client(timeout=180, headers=headers) as client:
        existing_response = client.get(args.base_url + "/api/paper-jobs")
        existing_response.raise_for_status()
        existing = {
            job["paper"]
            for job in existing_response.json()["items"]
        }
        results = []
        for code in CODES:
            pdf = args.root / code / "organized" / f"{code}_paper.pdf"
            if not pdf.is_file():
                results.append({
                    "candidate_id": code,
                    "action": "missing_pdf",
                    "pdf": str(pdf),
                })
                continue
            if code in existing:
                results.append({
                    "candidate_id": code,
                    "action": "already_imported",
                    "pdf": str(pdf),
                })
                continue
            with pdf.open("rb") as stream:
                response = client.post(
                    args.base_url + "/api/paper-jobs",
                    data={"paper": code, "scope": "all"},
                    files={"file": (pdf.name, stream, "application/pdf")},
                )
            if response.is_error:
                results.append({
                    "candidate_id": code,
                    "action": "error",
                    "status": response.status_code,
                    "detail": response.text,
                    "pdf": str(pdf),
                })
                continue
            job = response.json()
            results.append({
                "candidate_id": code,
                "action": "imported",
                "job_id": job["id"],
                "status": job["status"],
                "pages": job["page_count"],
                "network_calls_attempted": job["network_calls_attempted"],
                "pdf": str(pdf),
            })
            print(json.dumps(results[-1], ensure_ascii=False))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps({
            "schema": "tifigure-holdout-paper-import/1",
            "results": results,
            "notice": "Local PDF intake only; no model calls were made.",
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "imported": sum(row["action"] == "imported" for row in results),
        "skipped": sum(row["action"] == "already_imported" for row in results),
        "errors": sum(row["action"] not in ("imported", "already_imported") for row in results),
        "output": str(args.output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
