"""Load profile field catalogs and validate quantity/unit semantics."""

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .contracts import CoreModel


CATALOG_SCHEMA = "paper-profile-field-catalog/1"


class ProfileField(CoreModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,80}$")
    label: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=50)
    semantic_path: str = Field(pattern=r"^[a-z][a-z0-9_.]{1,200}$")
    canonical_unit: str = Field(min_length=1, max_length=80)
    accepted_units: list[str] = Field(min_length=1, max_length=50)
    notes: str = Field(default="", max_length=1000)


class ProfileFieldCatalog(CoreModel):
    schema_version: Literal["paper-profile-field-catalog/1"] = CATALOG_SCHEMA
    profile_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    fields: list[ProfileField] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_unique_fields(self):
        codes = [field.code for field in self.fields]
        paths = [field.semantic_path for field in self.fields]
        if len(codes) != len(set(codes)):
            raise ValueError("Profile field codes must be unique.")
        if len(paths) != len(set(paths)):
            raise ValueError("Profile semantic paths must be unique.")
        quantity_owners = {}
        for field in self.fields:
            for candidate in [field.code, *field.aliases]:
                token = _token(candidate)
                if not token:
                    raise ValueError("Profile quantity aliases cannot be empty.")
                owner = quantity_owners.get(token)
                if owner is not None and owner != field.code:
                    raise ValueError(
                        f"Profile quantity alias {candidate!r} is ambiguous "
                        f"between {owner!r} and {field.code!r}."
                    )
                quantity_owners[token] = field.code
        return self


def _token(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")


def _unit_token(value):
    translated = str(value or "").casefold().translate(
        str.maketrans({"²": "2", "³": "3", "¹": "1", "−": "-"})
    )
    return re.sub(r"[\s_]+", "", translated)


def load_catalog(path, profile):
    source = Path(path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    catalog = ProfileFieldCatalog.model_validate(payload)
    if catalog.profile_id != profile.id:
        raise ValueError(
            f"Field catalog profile {catalog.profile_id!r} does not match {profile.id!r}."
        )
    return catalog


def find_field(catalog, quantity):
    token = _token(quantity)
    if not token:
        return None
    for field in catalog.fields:
        candidates = [field.code, *field.aliases]
        if token in {_token(candidate) for candidate in candidates}:
            return field
    return None


def validate_quantity(catalog, quantity, unit):
    field = find_field(catalog, quantity)
    if field is None:
        return {
            "quantity_status": "not_in_catalog",
            "unit_status": "not_checked",
            "matched_field": None,
            "canonical_unit": None,
            "suggested_path": None,
            "message": "Unknown quantity; keep it as an explicit pending mapping.",
        }
    if not str(unit or "").strip():
        return {
            "quantity_status": "matched",
            "unit_status": "not_reported",
            "matched_field": field.code,
            "canonical_unit": field.canonical_unit,
            "suggested_path": field.semantic_path,
            "message": "The source does not report a unit for this quantity.",
        }
    unit_token = _unit_token(unit)
    matched_unit = next(
        (
            candidate
            for candidate in field.accepted_units
            if _unit_token(candidate) == unit_token
        ),
        None,
    )
    if matched_unit is None:
        return {
            "quantity_status": "matched",
            "unit_status": "incompatible",
            "matched_field": field.code,
            "canonical_unit": field.canonical_unit,
            "suggested_path": field.semantic_path,
            "message": (
                f"Unit {unit!r} is not accepted for {field.label}; "
                f"expected one of {', '.join(field.accepted_units)}."
            ),
        }
    return {
        "quantity_status": "matched",
        "unit_status": "matched",
        "matched_field": field.code,
        "canonical_unit": field.canonical_unit,
        "suggested_path": field.semantic_path,
        "message": f"Matched {field.label} with unit {matched_unit}.",
    }
