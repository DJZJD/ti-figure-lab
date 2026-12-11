from pathlib import Path

import pytest

from backend.core import profile_fields, profiles


ROOT = Path(__file__).resolve().parent.parent


def catalog():
    registry = profiles.load_registry(ROOT / 'profiles')
    titanium = registry['titanium']
    relative = titanium.contracts['field_catalog']
    return profile_fields.load_catalog(ROOT / relative, titanium)


def test_titanium_catalog_matches_quantity_aliases_and_units():
    data = catalog()

    uts = profile_fields.validate_quantity(data, 'UTS', 'MPa')
    assert uts['quantity_status'] == 'matched'
    assert uts['unit_status'] == 'matched'
    assert uts['matched_field'] == 'tensile_strength'
    assert uts['suggested_path'] == 'mechanical.tensile_strength'

    missing_celsius = profile_fields.validate_quantity(
        data, 'solution temp', 'degC'
    )
    assert missing_celsius['matched_field'] == 'solution_temperature'
    assert missing_celsius['unit_status'] == 'matched'


def test_catalog_preserves_unknown_quantities_and_incompatible_units():
    data = catalog()

    unknown = profile_fields.validate_quantity(data, 'fatigue_life', 'cycles')
    assert unknown['quantity_status'] == 'not_in_catalog'
    assert unknown['unit_status'] == 'not_checked'

    incompatible = profile_fields.validate_quantity(data, 'yield_strength', 'J')
    assert incompatible['quantity_status'] == 'matched'
    assert incompatible['unit_status'] == 'incompatible'
    assert 'expected one of' in incompatible['message']

    no_unit = profile_fields.validate_quantity(data, 'elongation', '')
    assert no_unit['unit_status'] == 'not_reported'


def test_catalog_rejects_duplicate_paths():
    payload = {
        'schema_version': 'paper-profile-field-catalog/1',
        'profile_id': 'titanium',
        'fields': [
            {
                'code': 'first',
                'label': 'First',
                'semantic_path': 'mechanical.value',
                'canonical_unit': 'MPa',
                'accepted_units': ['MPa'],
            },
            {
                'code': 'second',
                'label': 'Second',
                'semantic_path': 'mechanical.value',
                'canonical_unit': 'MPa',
                'accepted_units': ['MPa'],
            },
        ],
    }
    with pytest.raises(ValueError, match='paths must be unique'):
        profile_fields.ProfileFieldCatalog.model_validate(payload)


def test_catalog_rejects_ambiguous_quantity_aliases():
    payload = {
        'schema_version': 'paper-profile-field-catalog/1',
        'profile_id': 'titanium',
        'fields': [
            {
                'code': 'first',
                'label': 'First',
                'aliases': ['shared name'],
                'semantic_path': 'mechanical.first',
                'canonical_unit': 'MPa',
                'accepted_units': ['MPa'],
            },
            {
                'code': 'second',
                'label': 'Second',
                'aliases': ['Shared-Name'],
                'semantic_path': 'mechanical.second',
                'canonical_unit': 'MPa',
                'accepted_units': ['MPa'],
            },
        ],
    }
    with pytest.raises(ValueError, match='ambiguous'):
        profile_fields.ProfileFieldCatalog.model_validate(payload)
