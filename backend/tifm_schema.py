"""TiFM canonical field contract, legacy normalization and read-only audits."""
import copy
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = ROOT / "configs/tifm-canonical-contract.json"
DEFAULT_VOCABULARY = ROOT / "configs/tifm-descriptor-vocabulary.json"


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_contract(path=DEFAULT_CONTRACT):
    contract = load_json(path)
    if contract.get("schema") != "tifigure-tifm-canonical-contract/1":
        raise ValueError("Unsupported TiFM canonical contract.")
    fields = contract.get("fields")
    if not isinstance(fields, list) or not fields:
        raise ValueError("The canonical contract must define fields.")
    names = [field.get("name") for field in fields]
    if any(not isinstance(name, str) or not name for name in names) or len(names) != len(set(names)):
        raise ValueError("Canonical field names must be unique non-empty strings.")
    nameset = set(names)
    aliases = contract.get("aliases", {})
    if not isinstance(aliases, dict):
        raise ValueError("Aliases must be an object.")
    for alias, target in aliases.items():
        if not isinstance(alias, str) or not alias or alias in nameset:
            raise ValueError(f"Invalid alias: {alias!r}")
        if target not in nameset:
            raise ValueError(f"Alias {alias!r} points to unknown field {target!r}.")
    for object_name, object_fields in contract.get("objects", {}).items():
        if object_name not in nameset:
            raise ValueError(f"Object definition {object_name!r} is not a top-level field.")
        subnames = [field.get("name") for field in object_fields]
        if any(not isinstance(name, str) or not name for name in subnames):
            raise ValueError(f"Invalid nested field in {object_name}.")
        if len(subnames) != len(set(subnames)):
            raise ValueError(f"Duplicate nested fields in {object_name}.")
    return contract


def value_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_matches(expected, value):
    actual = value_type(value)
    if value is None:
        return True
    if isinstance(expected, list):
        return any(_type_matches(item, value) for item in expected)
    if expected == "number":
        return actual in ("integer", "number")
    if expected == "integer":
        return actual == "integer"
    return actual == expected


def _default(field):
    return copy.deepcopy(field["default"]) if "default" in field else None


def _conflict(diagnostics, path, kept, ignored, reason):
    diagnostics["conflicts"].append({
        "path": path,
        "kept": kept,
        "ignored": ignored,
        "reason": reason,
    })


def _merge_dict(existing, incoming, path, diagnostics):
    if not isinstance(existing, dict) or not isinstance(incoming, dict):
        if existing != incoming:
            _conflict(
                diagnostics,
                path,
                value_type(existing),
                value_type(incoming),
                "Conflicting values for an aliased top-level field.",
            )
        return existing
    merged = copy.deepcopy(existing)
    for key, value in incoming.items():
        child_path = f"{path}.{key}"
        if key not in merged or merged[key] is None:
            merged[key] = copy.deepcopy(value)
        elif merged[key] != value:
            _conflict(
                diagnostics,
                child_path,
                merged[key],
                value,
                "Canonical field wins over a conflicting legacy alias.",
            )
    return merged


def _merge_composition_records(existing, incoming, diagnostics):
    if not isinstance(existing, list) or not isinstance(incoming, list):
        if existing != incoming:
            _conflict(
                diagnostics,
                "composition_records",
                value_type(existing),
                value_type(incoming),
                "Conflicting composition representations.",
            )
        return existing
    merged = copy.deepcopy(existing)
    by_id = {
        record["composition_id"]: index
        for index, record in enumerate(merged)
        if isinstance(record, dict) and isinstance(record.get("composition_id"), str)
    }
    for record in incoming:
        if not isinstance(record, dict):
            if record not in merged:
                merged.append(copy.deepcopy(record))
            continue
        composition_id = record.get("composition_id")
        if isinstance(composition_id, str) and composition_id in by_id:
            index = by_id[composition_id]
            merged[index] = _merge_dict(
                merged[index],
                record,
                f"composition_records[{index}]",
                diagnostics,
            )
        elif record not in merged:
            merged.append(copy.deepcopy(record))
            if isinstance(composition_id, str):
                by_id[composition_id] = len(merged) - 1
    return merged


def _convert_alias(alias, value):
    if alias == "alloy_system":
        if isinstance(value, str):
            return {"alloy_system_raw": value}
        return value
    if alias in ("round", "round_stage"):
        return {"round" if alias == "round" else "round_stage": copy.deepcopy(value)}
    return copy.deepcopy(value)


def _merge_alias_value(target, existing, incoming, alias, diagnostics):
    if target in ("paper_metadata", "material_system",
                  "characterization_modality_status", "processing_stage"):
        return _merge_dict(existing, incoming, target, diagnostics)
    if target == "composition_records":
        return _merge_composition_records(existing, incoming, diagnostics)
    if existing != incoming:
        _conflict(
            diagnostics,
            target,
            existing,
            incoming,
            f"Canonical field wins over alias {alias}.",
        )
    return existing


def _fill_object(record, definition, diagnostics, changed, prefix):
    for field in definition:
        name = field["name"]
        if name not in record:
            record[name] = _default(field)
            changed.append(name)
        elif not _type_matches(field["type"], record[name]):
            diagnostics["type_mismatches"].append({
                "path": f"{prefix}.{name}",
                "expected": field["type"],
                "actual": value_type(record[name]),
            })


def normalize_master(master, contract=None):
    """Return a canonical copy and diagnostics. The input object is not changed."""
    contract = contract or load_contract()
    if not isinstance(master, dict):
        raise ValueError("A TiFM master must be a JSON object.")
    fields = contract["fields"]
    aliases = contract["aliases"]
    canonical_names = {field["name"] for field in fields}
    source = copy.deepcopy(master)
    normalized = {}
    diagnostics = {
        "aliases_used": [],
        "conflicts": [],
        "type_mismatches": [],
        "defaults_filled": [],
        "unknown_top_level_fields": sorted(
            key for key in source
            if key not in canonical_names and key not in aliases
        ),
        "coercions": [],
    }
    sources_present = defaultdict(list)

    for field in fields:
        name = field["name"]
        if name in source:
            normalized[name] = copy.deepcopy(source[name])
            sources_present[name].append(name)

    for alias, target in aliases.items():
        if alias not in source:
            continue
        diagnostics["aliases_used"].append({"alias": alias, "target": target})
        sources_present[target].append(alias)
        incoming = _convert_alias(alias, source[alias])
        if target in normalized:
            normalized[target] = _merge_alias_value(
                target, normalized[target], incoming, alias, diagnostics
            )
        else:
            normalized[target] = incoming

    for field in fields:
        name = field["name"]
        if name not in normalized:
            normalized[name] = _default(field)
            diagnostics["defaults_filled"].append(name)
        elif not _type_matches(field["type"], normalized[name]):
            diagnostics["type_mismatches"].append({
                "path": name,
                "expected": field["type"],
                "actual": value_type(normalized[name]),
            })

    deferred = normalized.get("deferred_or_out_of_scope_items")
    if isinstance(deferred, dict):
        flattened = []
        for group, values in deferred.items():
            if isinstance(values, list):
                for value in values:
                    item = copy.deepcopy(value)
                    if isinstance(item, dict):
                        item.setdefault("legacy_group", group)
                    flattened.append(item)
            else:
                flattened.append({
                    "legacy_group": group,
                    "value": copy.deepcopy(values),
                })
        normalized["deferred_or_out_of_scope_items"] = flattened
        diagnostics["coercions"].append({
            "path": "deferred_or_out_of_scope_items",
            "from": "object",
            "to": "array",
        })

    for object_name, definition in contract.get("objects", {}).items():
        record = normalized.get(object_name)
        if not isinstance(record, dict):
            if record is not None:
                diagnostics["type_mismatches"].append({
                    "path": object_name,
                    "expected": "object",
                    "actual": value_type(record),
                })
            normalized[object_name] = {}
            record = normalized[object_name]
        changed = []
        _fill_object(record, definition, diagnostics, changed, object_name)
        diagnostics["defaults_filled"].extend(
            f"{object_name}.{name}" for name in changed
        )

    paper_metadata = normalized.get("paper_metadata")
    if isinstance(paper_metadata, dict):
        authors = paper_metadata.get("authors")
        if isinstance(authors, str):
            paper_metadata["authors"] = [
                value.strip()
                for value in re.split(r"[;；]", authors)
                if value.strip()
            ]
            diagnostics["type_mismatches"] = [
                item for item in diagnostics["type_mismatches"]
                if item.get("path") != "paper_metadata.authors"
            ]
            diagnostics["coercions"].append({
                "path": "paper_metadata.authors",
                "from": "string",
                "to": "array",
            })
        if paper_metadata.get("author_list_status") == "unknown":
            if paper_metadata.get("authors"):
                paper_metadata["author_list_status"] = "reported"
            elif paper_metadata.get("first_author"):
                paper_metadata["author_list_status"] = "first_author_only"
            else:
                paper_metadata["author_list_status"] = "not_reported"

    diagnostics["source_fields_present"] = {
        name: aliases_seen
        for name, aliases_seen in sorted(sources_present.items())
    }
    diagnostics["missing_source_fields"] = [
        field["name"] for field in fields
        if field["name"] not in sources_present
    ]
    diagnostics["literal_none_paths"] = find_literal_none(source)
    return normalized, diagnostics


def _unknown_nested_fields(original, contract):
    unknown = []
    for object_name, definition in contract.get("objects", {}).items():
        value = original.get(object_name)
        if not isinstance(value, dict):
            continue
        known = {field["name"] for field in definition}
        for key in value:
            if key not in known:
                unknown.append(f"{object_name}.{key}")
    return sorted(unknown)


def audit_master(master, contract=None, vocabulary=None, include_normalized=False):
    contract = contract or load_contract()
    normalized, diagnostics = normalize_master(master, contract)
    return {
        "paper_short_id": master.get("paper_short_id"),
        "paper_id": master.get("paper_id"),
        "source_schema_version": master.get("schema_version"),
        "canonical_field_count": len(contract["fields"]),
        "source_top_level_field_count": len(master),
        "normalized_top_level_field_count": len(normalized),
        "missing_source_fields": diagnostics["missing_source_fields"],
        "aliases_used": diagnostics["aliases_used"],
        "conflicts": diagnostics["conflicts"],
        "type_mismatches": diagnostics["type_mismatches"],
        "coercions": diagnostics["coercions"],
        "defaults_filled": diagnostics["defaults_filled"],
        "unknown_top_level_fields": diagnostics["unknown_top_level_fields"],
        "unknown_nested_fields": _unknown_nested_fields(master, contract),
        "literal_none_paths": diagnostics["literal_none_paths"],
        "source_fields_present": diagnostics["source_fields_present"],
        "descriptor_audit": audit_descriptors(master, vocabulary) if vocabulary else None,
    }
    if include_normalized:
        result["normalized"] = normalized
    return result


def find_literal_none(value, path="/"):
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            found.extend(find_literal_none(child, f"{path}{key}/"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(find_literal_none(child, f"{path}{index}/"))
    elif isinstance(value, str) and value.strip().casefold() == "none":
        found.append(path)
    return found


def canonical_template(paper_id=None, paper_short_id=None, contract=None):
    """Create a complete empty master with every canonical field present."""
    contract = contract or load_contract()
    source = {
        "schema_version": contract["source_contract"],
        "paper_id": paper_id,
        "paper_short_id": paper_short_id,
    }
    normalized, _ = normalize_master(source, contract)
    return normalized


def normalize_term(value):
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"[\s_\-]+", " ", text)


def descriptor_index(vocabulary):
    index = {}
    terms = vocabulary.get("terms", []) if isinstance(vocabulary, dict) else []
    for term in terms:
        canonical = term.get("canonical_term")
        if not canonical:
            continue
        for value in [canonical, term.get("term_id"), *term.get("aliases", [])]:
            key = normalize_term(value)
            if key:
                index.setdefault(key, term)
    return index


def _descriptor_terms(observation):
    final_terms = list(observation.get("normalized_terms") or [])
    candidates = observation.get("review_candidate_terms") or {}
    candidate_terms = []
    if isinstance(candidates, dict):
        candidate_terms.extend(candidates.get("text_supported_terms_draft") or [])
        candidate_terms.extend(candidates.get("visual_terms_draft") or [])
    return final_terms, candidate_terms


def audit_descriptors(master, vocabulary):
    index = descriptor_index(vocabulary)
    observations = master.get("microstructure_observation_records") or []
    final_total = 0
    candidate_total = 0
    matched_total = 0
    unmatched = Counter()
    final_unapproved = Counter()
    pending = 0
    eligible = 0
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        if observation.get("review_status") == "pending_global_descriptor_review":
            pending += 1
        if observation.get("eligible_for_process_to_initial_microstructure_jsonl") is True:
            eligible += 1
        final_terms, candidate_terms = _descriptor_terms(observation)
        final_total += len(final_terms)
        candidate_total += len(candidate_terms)
        for term in [*final_terms, *candidate_terms]:
            match = index.get(normalize_term(term))
            if match:
                matched_total += 1
                if term in final_terms and match.get("status") != "approved":
                    final_unapproved[match.get("term_id")] += 1
            else:
                unmatched[str(term)] += 1
    return {
        "observations": len(observations),
        "pending_global_descriptor_review": pending,
        "eligible_for_initial_microstructure_jsonl": eligible,
        "final_term_mentions": final_total,
        "candidate_term_mentions": candidate_total,
        "matched_term_mentions": matched_total,
        "unmatched_term_mentions": sum(unmatched.values()),
        "unmatched_terms": dict(sorted(unmatched.items())),
        "final_terms_with_unapproved_vocabulary_status": dict(sorted(final_unapproved.items())),
    }


def digest_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def audit_paths(paths, contract=None, vocabulary=None):
    contract = contract or load_contract()
    reports = []
    for path in sorted(Path(path) for path in paths):
        raw = path.read_bytes()
        master = json.loads(raw.decode("utf-8-sig"))
        report = audit_master(master, contract, vocabulary)
        report["path"] = str(path)
        report["sha256"] = digest_bytes(raw)
        reports.append(report)
    field_coverage = {}
    for field in contract["fields"]:
        name = field["name"]
        field_coverage[name] = sum(
            name in report["source_fields_present"] for report in reports
        )
    unmatched_terms = defaultdict(lambda: {"mentions": 0, "papers": []})
    if vocabulary:
        for report in reports:
            paper = report.get("paper_short_id")
            descriptor = report.get("descriptor_audit") or {}
            for term, mentions in descriptor.get("unmatched_terms", {}).items():
                unmatched_terms[term]["mentions"] += mentions
                unmatched_terms[term]["papers"].append(paper)
    descriptor_gap = {
        "unique_unmatched_terms": len(unmatched_terms),
        "unmatched_term_mentions": sum(
            item["mentions"] for item in unmatched_terms.values()
        ),
        "terms": {
            term: {
                "mentions": item["mentions"],
                "papers": sorted(set(item["papers"])),
            }
            for term, item in sorted(
                unmatched_terms.items(),
                key=lambda pair: (-pair[1]["mentions"], pair[0]),
            )
        },
    }
    return {
        "schema": "tifigure-tifm-corpus-audit/1",
        "contract": contract["schema"],
        "contract_version": contract["version"],
        "paper_count": len(reports),
        "field_coverage": field_coverage,
        "summary": {
            "missing_field_mentions": sum(len(r["missing_source_fields"]) for r in reports),
            "alias_uses": sum(len(r["aliases_used"]) for r in reports),
            "conflicts": sum(len(r["conflicts"]) for r in reports),
            "type_mismatches": sum(len(r["type_mismatches"]) for r in reports),
            "coercions": sum(len(r["coercions"]) for r in reports),
            "unknown_top_level_fields": sum(len(r["unknown_top_level_fields"]) for r in reports),
            "unknown_nested_fields": sum(len(r["unknown_nested_fields"]) for r in reports),
            "literal_none_paths": sum(len(r["literal_none_paths"]) for r in reports),
        },
        "descriptor_gap": descriptor_gap,
        "papers": reports,
        "notice": "Read-only structural audit. A normalized copy is diagnostic only and does not certify scientific correctness or downstream-reader compatibility.",
    }
