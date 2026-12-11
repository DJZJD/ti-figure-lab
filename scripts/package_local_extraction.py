"""Package a local extraction candidate JSON as a draft TiFM workbook."""
import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.local_extraction import build_local_property_draft
from backend.tifm_export import write_generated_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    packet = json.loads(args.packet.read_text(encoding="utf-8"))
    draft, diagnostics = build_local_property_draft(packet, args.job_id)
    result = write_generated_package(
        draft,
        args.output_root,
        source_master=f"local-extraction:{packet['candidate_id']}",
        context={
            "paper_job_id": args.job_id,
            "local_extraction": True,
            "model_calls": 0,
            "draft_master": True,
            "final_master": False,
            "training_ready": False,
        },
    )
    result["draft_diagnostics"] = {
        "conflicts": len(diagnostics["conflicts"]),
        "type_mismatches": len(diagnostics["type_mismatches"]),
        "unknown_top_level_fields": diagnostics["unknown_top_level_fields"],
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
