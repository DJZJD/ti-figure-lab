"""Copy downloaded paper PDFs and figures into stable, reviewable names."""
import argparse
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
CODE_PATTERN = re.compile(r"^C\d+$", re.IGNORECASE)


def figure_from_name(name):
    """Return (kind, number) from common publisher image asset names."""
    lowered = name.casefold()
    if re.search(r"(?:-|_)ga\d*(?:_|\.|$)", lowered):
        return "graphical_abstract", None
    if re.search(r"(?:-|_)fx\d*(?:_|\.|$)", lowered):
        return "graphical_abstract", None
    match = re.search(r"(?:-|_)gr0*(\d+)(?:_|\.|$)", lowered)
    if match:
        return "figure", int(match.group(1))
    match = re.search(r"(?:-|_)g0*(\d+)(?:_|\.|$)", lowered)
    if match:
        return "figure", int(match.group(1))
    return "unknown", None


def figure_captions(text):
    """Extract the first compact caption candidate for each figure number."""
    compact = re.sub(r"\s+", " ", text or "")
    matches = list(re.finditer(
        r"(?i)(?:Figure|Fig\.)\s*(\d+)\s*[.:]?",
        compact,
    ))
    captions = {}
    for index, match in enumerate(matches):
        number = int(match.group(1))
        if number in captions:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(compact)
        caption = compact[match.start():min(end, match.start() + 900)].strip()
        captions[number] = caption
    return captions


def image_size(path):
    try:
        from PIL import Image
        with Image.open(path) as image:
            return image.width, image.height
    except Exception:
        return None, None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_candidates(path):
    if not path:
        return {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return {
            row["candidate_id"].upper(): row
            for row in csv.DictReader(stream)
        }


def pdf_text(path):
    try:
        import pdfplumber
    except ModuleNotFoundError:
        return "", "pdfplumber is not installed"
    try:
        with pdfplumber.open(path) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages), None
    except Exception as error:
        return "", str(error)


def organize_folder(folder, candidate=None):
    code = folder.name.upper()
    pdfs = sorted(
        path for path in folder.iterdir()
        if path.is_file() and path.suffix.casefold() == ".pdf"
    )
    images = sorted(
        path for path in folder.iterdir()
        if path.is_file() and path.suffix.casefold() in IMAGE_EXTENSIONS
    )
    if not pdfs:
        raise ValueError("No PDF found.")
    if len(pdfs) > 1:
        raise ValueError("Multiple PDFs found; select one before organizing.")
    output = folder / "organized"
    if output.exists():
        raise ValueError("organized/ already exists; no files were overwritten.")

    text, text_error = pdf_text(pdfs[0])
    captions = figure_captions(text)
    rows = []
    names_used = {}
    for image in images:
        kind, number = figure_from_name(image.name)
        if kind == "figure":
            stem = f"{code}_Fig{number:02d}"
        elif kind == "graphical_abstract":
            stem = f"{code}_GraphicalAbstract"
        else:
            stem = f"{code}_Image"
        count = names_used.get(stem, 0) + 1
        names_used[stem] = count
        if kind == "unknown" or count > 1:
            stem = f"{stem}_{count:02d}" if kind == "unknown" else f"{stem}_part{count:02d}"
        target = f"{stem}{image.suffix.casefold()}"
        width, height = image_size(image)
        rows.append({
            "candidate_id": code,
            "doi": (candidate or {}).get("doi", ""),
            "source_file": image.name,
            "organized_file": target,
            "asset_kind": kind,
            "figure_number": number if number is not None else "",
            "caption_in_pdf": captions.get(number, "") if number is not None else "",
            "caption_found": bool(captions.get(number)) if number is not None else "",
            "width_px": width or "",
            "height_px": height or "",
            "bytes": image.stat().st_size,
            "sha256": digest(image),
        })

    output.mkdir()
    pdf_target = output / f"{code}_paper.pdf"
    shutil.copy2(pdfs[0], pdf_target)
    for row in rows:
        source = folder / row["source_file"]
        shutil.copy2(source, output / row["organized_file"])

    manifest = {
        "schema": "tifigure-organized-paper-download/1",
        "candidate_id": code,
        "title": (candidate or {}).get("title"),
        "doi": (candidate or {}).get("doi"),
        "source_pdf": pdfs[0].name,
        "organized_pdf": pdf_target.name,
        "pdf_sha256": digest(pdf_target),
        "pdf_text_error": text_error,
        "captions_found": sorted(captions),
        "images": rows,
        "notice": (
            "Originals are retained. Figure numbers are derived from publisher "
            "asset names and should be checked against the saved captions."
        ),
    }
    (output / f"{code}_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (output / f"{code}_figures.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys() if rows else [
            "candidate_id", "doi", "source_file", "organized_file",
            "asset_kind", "figure_number", "caption_in_pdf", "caption_found",
            "width_px", "height_px", "bytes", "sha256",
        ])
        writer.writeheader()
        writer.writerows(rows)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--candidates", type=Path)
    parser.add_argument("--codes", nargs="+")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    candidates = load_candidates(args.candidates)
    requested = {value.upper() for value in args.codes} if args.codes else None
    folders = sorted(
        path for path in args.root.iterdir()
        if path.is_dir() and CODE_PATTERN.fullmatch(path.name)
        and (requested is None or path.name.upper() in requested)
    )
    if not folders:
        raise SystemExit("No candidate folders found.")
    if not args.apply:
        print(json.dumps({
            "dry_run": True,
            "folders": [folder.name for folder in folders],
        }))
        return
    results = []
    for folder in folders:
        result = organize_folder(folder, candidates.get(folder.name.upper()))
        results.append({
            "candidate_id": result["candidate_id"],
            "organized": str(folder / "organized"),
            "images": len(result["images"]),
            "captions_found": len(result["captions_found"]),
            "pdf_text_error": result["pdf_text_error"],
        })
    print(json.dumps({"folders": len(results), "results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
