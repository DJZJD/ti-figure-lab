"""Read-only audit of TiFM paper masters against the canonical field contract."""
import argparse
import json
from pathlib import Path

from backend.tifm_schema import (
    DEFAULT_CONTRACT,
    DEFAULT_VOCABULARY,
    audit_paths,
    load_contract,
    load_json,
)


ROOT = Path(__file__).resolve().parents[1]


def master_paths(source_root, papers):
    paths = []
    for paper in papers:
        path = source_root / paper / "round 2 output" / (
            f"TiFM_{paper}_master_self_contained_v0.1.json"
        )
        if path.is_file():
            paths.append(path)
    return paths


def markdown_report(report):
    lines = [
        "# TiFM canonical contract audit",
        "",
        f"Contract: `{report['contract']}` version `{report['contract_version']}`",
        f"Papers: {report['paper_count']}",
        "",
        "## Corpus summary",
        "",
        "| Check | Count |",
        "| --- | ---: |",
    ]
    for key, value in report["summary"].items():
        lines.append(f"| {key.replace('_', ' ')} | {value} |")
    if report.get("descriptor_gap"):
        lines.append(
            f"| unique unmatched descriptor terms | "
            f"{report['descriptor_gap']['unique_unmatched_terms']} |"
        )
        lines.append(
            f"| unmatched descriptor term mentions | "
            f"{report['descriptor_gap']['unmatched_term_mentions']} |"
        )
    lines.extend([
        "",
        "## Paper-level results",
        "",
        "| Paper | Missing fields | Aliases | Conflicts | Unknown top-level | Descriptor pending | Unmatched terms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for paper in report["papers"]:
        descriptor = paper.get("descriptor_audit") or {}
        lines.append(
            f"| {paper.get('paper_short_id')} | {len(paper['missing_source_fields'])} | "
            f"{len(paper['aliases_used'])} | {len(paper['conflicts'])} | "
            f"{len(paper['unknown_top_level_fields'])} | "
            f"{descriptor.get('pending_global_descriptor_review', 0)} | "
            f"{descriptor.get('unmatched_term_mentions', 0)} |"
        )
    lines.extend([
        "",
        "## Source fields filled by default",
        "",
    ])
    for paper in report["papers"]:
        fields = ", ".join(f"`{name}`" for name in paper["missing_source_fields"])
        lines.append(f"- {paper.get('paper_short_id')}: {fields or 'None'}")
    gap = report.get("descriptor_gap") or {}
    top_gap = list((gap.get("terms") or {}).items())[:25]
    if top_gap:
        lines.extend([
            "",
            "## Top unmatched descriptor terms",
            "",
            "| Term | Mentions | Papers |",
            "| --- | ---: | --- |",
        ])
        for term, item in top_gap:
            lines.append(
                f"| `{term}` | {item['mentions']} | {', '.join(item['papers'])} |"
            )
    lines.extend([
        "",
        "## Field coverage",
        "",
        "| Canonical field | Papers present |",
        "| --- | ---: |",
    ])
    for field, count in report["field_coverage"].items():
        lines.append(f"| `{field}` | {count}/{report['paper_count']} |")
    lines.extend([
        "",
        "## Alias use",
        "",
    ])
    for paper in report["papers"]:
        if paper["aliases_used"]:
            uses = ", ".join(
                f"`{item['alias']}` -> `{item['target']}`"
                for item in paper["aliases_used"]
            )
            lines.append(f"- {paper.get('paper_short_id')}: {uses}")
    if not any(paper["aliases_used"] for paper in report["papers"]):
        lines.append("- None")
    lines.extend([
        "",
        "This audit does not modify source masters and does not certify scientific correctness.",
        "",
    ])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument(
        "--papers",
        nargs="+",
        default=["P008", "P016", "P017", "P019", "P020", "P021"],
    )
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--vocabulary", type=Path, default=DEFAULT_VOCABULARY)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "outputs/tifm-canonical-audit.json",
    )
    args = parser.parse_args()

    contract = load_contract(args.contract)
    vocabulary = load_json(args.vocabulary) if args.vocabulary.is_file() else None
    paths = master_paths(args.source_root, args.papers)
    if len(paths) != len(args.papers):
        found = {path.stem.split("_")[1] for path in paths}
        missing = [paper for paper in args.papers if paper not in found]
        raise SystemExit(f"Missing TiFM masters for: {', '.join(missing)}")
    report = audit_paths(paths, contract, vocabulary)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    markdown_path = args.output.with_suffix(".md")
    markdown_path.write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps({
        "papers": report["paper_count"],
        "json": str(args.output),
        "markdown": str(markdown_path),
        "summary": report["summary"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
