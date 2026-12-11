"""Load material profiles without importing their implementation into the core."""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from .contracts import CoreModel


PROFILE_SCHEMA = "paper-profile/1"


class ProfileSpec(CoreModel):
    schema_version: Literal["paper-profile/1"] = PROFILE_SCHEMA
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    version: str = Field(pattern=r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")
    display_name: str = Field(min_length=1, max_length=200)
    material_family: str = Field(min_length=1, max_length=100)
    status: Literal["active", "planned", "disabled"] = "planned"
    capabilities: list[str] = Field(default_factory=list, max_length=100)
    contracts: dict[str, str] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=4000)

    @field_validator("contracts", "prompts")
    @classmethod
    def validate_relative_paths(cls, values):
        for name, relative in values.items():
            path = Path(relative)
            if not name.strip() or not relative.strip():
                raise ValueError("Profile paths require a name and relative value.")
            if path.is_absolute() or path.drive or ".." in path.parts:
                raise ValueError(
                    f"Profile path for {name!r} must stay inside the repository."
                )
        return values


def load_profile(path):
    source = Path(path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    profile = ProfileSpec.model_validate(payload)
    if source.stem != "profile":
        raise ValueError("Profile definitions must be named profile.json.")
    if source.parent.name != profile.id:
        raise ValueError(
            f"Profile ID {profile.id!r} does not match directory {source.parent.name!r}."
        )
    repository_root = source.parents[2]
    for section in (profile.contracts, profile.prompts):
        for relative in section.values():
            if not (repository_root / relative).is_file():
                raise ValueError(f"Profile asset is missing: {relative}")
    return profile


def load_registry(root):
    base = Path(root)
    if not base.is_dir():
        raise ValueError(f"Profile directory does not exist: {base}")
    profiles = {}
    for path in sorted(base.glob("*/profile.json")):
        profile = load_profile(path)
        if profile.id in profiles:
            raise ValueError(f"Duplicate profile ID: {profile.id}")
        profiles[profile.id] = profile
    return dict(sorted(profiles.items()))
