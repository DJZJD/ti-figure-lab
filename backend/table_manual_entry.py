"""Append-only manual table drafts for parser failures."""
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


SCHEMA = "tifigure-manual-table-workbench/1"
CANDIDATE_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")
DRAFT_HASH = re.compile(r"^[0-9a-f]{64}$")
LOCK = threading.Lock()


class ManualColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=200)
    unit: str = Field(default="", max_length=80)


class ManualTableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_comparison_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_draft_hash: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    status: str = Field(pattern=r"^(draft|source_checked_structure)$")
    columns: list[ManualColumn] = Field(min_length=1, max_length=20)
    rows: list[list[str]] = Field(min_length=1, max_length=100)
    note: str = Field(min_length=3, max_length=2000)

    @model_validator(mode="after")
    def validate_table_shape(self):
        width = len(self.columns)
        for column_index, column in enumerate(self.columns, start=1):
            if not column.label.strip():
                raise ValueError(f"Column {column_index} requires a label.")
        for row_index, row in enumerate(self.rows, start=1):
            if len(row) != width:
                raise ValueError(
                    f"Row {row_index} has {len(row)} cells; expected {width}."
                )
            for column_index, cell in enumerate(row, start=1):
                if len(cell) > 500:
                    raise ValueError(
                        f"Row {row_index}, column {column_index} exceeds 500 characters."
                    )
                if self.status == "source_checked_structure" and not cell.strip():
                    raise ValueError(
                        "Source-checked structures require every cell to be explicit; "
                        "use not_reported when the paper does not provide a value."
                    )
        return self


def _path(root, table_candidate_id):
    if not CANDIDATE_ID.fullmatch(str(table_candidate_id)):
        raise ValueError("Invalid table candidate ID.")
    return Path(root) / f"{table_candidate_id}.json"


def load(root, table_candidate_id):
    path = _path(root, table_candidate_id)
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != SCHEMA:
        raise ValueError("Unsupported manual table artifact.")
    return payload.get("current")


def _draft_hash(candidate, request, parent_draft_hash, columns, rows):
    payload = {
        "schema": SCHEMA,
        "candidate_id": candidate["candidate_id"],
        "table_candidate_id": candidate["table_candidate_id"],
        "candidate_comparison_hash": candidate["comparison_hash"],
        "parent_draft_hash": parent_draft_hash,
        "status": request.status,
        "columns": columns,
        "rows": rows,
    }
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def record(root, candidate, request):
    if request.expected_comparison_hash != candidate["comparison_hash"]:
        raise ValueError("Candidate comparison changed; refresh before saving the table.")
    path = _path(root, candidate["table_candidate_id"])
    with LOCK:
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("schema") != SCHEMA:
                raise ValueError("Unsupported manual table artifact.")
            current = payload.get("current") or {}
            if current.get("candidate_comparison_hash") != candidate["comparison_hash"]:
                raise ValueError(
                    "Candidate comparison changed; a new manual table history is required."
                )
            if not request.expected_draft_hash:
                raise ValueError("The current manual draft hash is required.")
            if request.expected_draft_hash != current.get("draft_hash"):
                raise ValueError("Manual table changed; refresh before saving a revision.")
            parent_draft_hash = current.get("draft_hash")
            revision = int(current.get("revision") or 0) + 1
        else:
            if request.expected_draft_hash:
                raise ValueError("No manual draft exists for this candidate.")
            payload = {
                "schema": SCHEMA,
                "table_candidate_id": candidate["table_candidate_id"],
                "history": [],
            }
            parent_draft_hash = None
            revision = 1
        columns = [
            {"label": column.label.strip(), "unit": column.unit.strip()}
            for column in request.columns
        ]
        rows = [[cell.strip() for cell in row] for row in request.rows]
        entry = {
            "manual_entry_id": str(uuid4()),
            "revision": revision,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "candidate_id": candidate["candidate_id"],
            "table_candidate_id": candidate["table_candidate_id"],
            "candidate_comparison_hash": candidate["comparison_hash"],
            "source_page": candidate.get("page"),
            "source_caption": candidate.get("caption"),
            "status": request.status,
            "columns": columns,
            "rows": rows,
            "note": request.note,
            "parent_draft_hash": parent_draft_hash,
            "draft_hash": _draft_hash(
                candidate, request, parent_draft_hash, columns, rows
            ),
            "scope": "manual_table_structure_not_scientific_value_approval",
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
