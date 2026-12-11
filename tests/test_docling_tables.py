from backend.docling_tables import (
    extract_document,
    merge_pdfplumber_fallback,
)


def caption(ref, page, text, top, bottom):
    return {
        "self_ref": ref,
        "label": "caption",
        "text": text,
        "prov": [{"page_no": page, "bbox": {"l": 10, "t": top, "r": 300, "b": bottom}}],
    }


def table(ref, page, top, bottom, rows):
    return {
        "self_ref": ref,
        "prov": [{"page_no": page, "bbox": {"l": 10, "t": top, "r": 400, "b": bottom}}],
        "data": {"grid": [[{"text": cell} for cell in row] for row in rows]},
    }


def test_caption_association_uses_same_page_nearest_vertical_table():
    document = {
        "schema_name": "DoclingDocument",
        "version": "1.11.0",
        "texts": [
            caption("#/texts/0", 3, "Table 1. Chemical composition", 328, 320),
            caption("#/texts/1", 3, "Table 2. Heat treatment conditions", 258, 250),
        ],
        "tables": [
            table("#/tables/0", 3, 313, 279, [["Element"], ["Al"]]),
            table("#/tables/1", 3, 242, 110, [["Sample"], ["810AC"]]),
        ],
    }
    payload = extract_document(document, "P", "P.pdf")
    assert payload["tables"][0]["table_number"] == 1
    assert payload["tables"][0]["caption"].startswith("Table 1.")
    assert payload["tables"][1]["table_number"] == 2
    assert payload["tables"][1]["caption"].startswith("Table 2.")


def test_caption_without_period_after_number_is_supported():
    document = {
        "texts": [caption("#/texts/0", 2, "Table 1 Chemical composition", 740, 720)],
        "tables": [table("#/tables/0", 2, 700, 650, [["Al"], ["6.2"]])],
    }
    payload = extract_document(document, "P", "P.pdf")
    assert payload["tables"][0]["table_number"] == 1
    assert payload["tables"][0]["caption"].startswith("Table 1 Chemical")


def test_cross_page_fragments_are_retained_and_related():
    document = {
        "texts": [
            caption("#/texts/0", 9, "Table 4. Mechanical properties", 82, 73),
            caption("#/texts/1", 10, "Table 4. Mechanical properties", 744, 736),
        ],
        "tables": [
            table("#/tables/0", 9, 67, 0, [["Sample", "UTS"], ["None", "936"], ["810AC", "987"]]),
            table("#/tables/1", 10, 729, 630, [["Sample", "UTS"], ["None", "936"], ["810AC", "987"], ["810WQ", "984"]]),
        ],
    }
    payload = extract_document(document, "P", "P.pdf")
    assert len(payload["tables"]) == 2
    first = payload["tables"][0]
    assert first["fragment_group_id"] == "table-4"
    assert first["fragment_relationships"][0]["type"] == "row_subset_of"
    assert next(t for t in payload["tables"] if t["page"] == 9)["table_number"] == 4


def test_embedded_caption_without_table_is_reported_as_unresolved():
    document = {
        "texts": [{
            "self_ref": "#/texts/0",
            "label": "text",
            "text": "Body text. Table1.Lamellar alpha width and mechanical properties. More text.",
            "prov": [{"page_no": 5, "bbox": {"l": 10, "t": 400, "r": 500, "b": 380}}],
        }],
        "tables": [],
    }
    payload = extract_document(document, "P", "P.pdf")
    assert payload["tables"] == []
    assert payload["unresolved_table_captions"][0]["table_number"] == 1
    assert payload["unresolved_table_captions"][0]["page"] == 5


def test_merge_adds_only_pdfplumber_candidate_for_unresolved_caption():
    docling = {
        "tables": [],
        "unresolved_table_captions": [{
            "table_number": 1,
            "page": 5,
            "text_ref": "#/texts/0",
            "bbox": {"l": 10, "t": 400, "r": 500, "b": 380},
        }],
    }
    baseline = {"tables": [
        {"table_candidate_id": "P-P005-T01", "page": 5, "rows": [["Table1. Lamellar alpha width"], ["510 C", "1365"]]},
        {"table_candidate_id": "P-P006-T01", "page": 6, "rows": [["ordinary two column prose"], ["no table title"]]},
    ]}
    merged = merge_pdfplumber_fallback(docling, baseline)
    assert len(merged["tables"]) == 1
    item = merged["tables"][0]
    assert item["merge_role"] == "pdfplumber_fallback_docling_miss"
    assert "docling_missed_table" in item["integrity_flags"]
    assert item["caption_page"] == 5
    assert item["caption_bbox"] == {"l": 10, "t": 400, "r": 500, "b": 380}
    assert merged["merge_summary"]["pdfplumber_fallbacks"] == 1
    assert merged["merge_summary"]["fallback_covered_table_captions"] == 1
    assert merged["merge_summary"]["unresolved_after_fallback"] == 0
    assert merged["unresolved_table_captions"][0]["resolution_status"] == (
        "covered_by_pdfplumber_fallback_unverified"
    )
    assert merged["unresolved_table_captions"][0][
        "fallback_table_candidate_ids"
    ] == ["P-P005-T01"]


def test_body_reference_is_not_an_unresolved_table_caption():
    document = {
        "texts": [{
            "label": "text",
            "text": "The statistical results are listed in Table 1. The value increases after aging.",
            "prov": [{"page_no": 4, "bbox": {"l": 10, "t": 300, "r": 500, "b": 260}}],
        }],
        "tables": [],
    }
    payload = extract_document(document, "P", "P.pdf")
    assert payload["unresolved_table_captions"] == []


def test_interleaved_table_title_recovers_pdfplumber_fallback():
    document = {
        "texts": [{
            "label": "text",
            "text": "elongation overall inTable 1. Lamellar alpha width and mechanical properties of samples at different aging temperatures.",
            "prov": [{"page_no": 5, "bbox": {"l": 10, "t": 450, "r": 500, "b": 420}}],
        }],
        "tables": [],
    }
    docling = extract_document(document, "P", "P.pdf")
    baseline = {"tables": [{
        "table_candidate_id": "P-P005-T01",
        "page": 5,
        "rows": [
            ["Table 1. Lamellar alpha width", "mechanical properties"],
            ["510 C", "1365", "1260", "26.5"],
        ],
    }]}
    merged = merge_pdfplumber_fallback(docling, baseline)
    assert len(merged["tables"]) == 1
    assert merged["tables"][0]["table_number"] == 1
    assert merged["tables"][0]["caption"].startswith("Table 1.")
