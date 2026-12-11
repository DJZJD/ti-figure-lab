import json
import zipfile

from openpyxl import Workbook

from scripts.validate_local_packages import validate_package


def test_validate_package_checks_rows_and_nonfinal_state(tmp_path):
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("property_manual_extraction")
    headers = [
        "sample_id",
        "property_name",
        "value",
        "unit",
        "data_origin",
        "value_status",
        "source_figure_or_table",
        "confidence",
    ]
    sheet.append(headers)
    sheet.append([
        "S1",
        "yield_strength",
        800,
        "MPa",
        "author_reported",
        "reported_numeric",
        "Table 1",
        "pending_review",
    ])
    raw = tmp_path / "book.xlsx"
    workbook.save(raw)
    archive_path = tmp_path / "C01.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.write(raw, "C01/C01.standard.xlsx")
        archive.writestr(
            "C01/C01.canonical.json",
            json.dumps({"training_data_readiness": {"eligible": False}}),
        )
        archive.writestr(
            "C01/manifest.json",
            json.dumps({"context": {"final_master": False, "training_ready": False}}),
        )
    result = validate_package("C01", archive_path, 1)
    assert result["property_rows"] == 1
    assert result["literal_none_cells"] == 0
    assert result["data_origin_counts"] == {"author_reported": 1}
