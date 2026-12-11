from scripts.extract_paper_tables import normalized_rows


def test_normalized_rows_trims_cells_and_drops_empty_rows():
    rows = normalized_rows([
        [' Sample ', 'YS  (MPa)', None],
        [None, '', ' '],
        ['A\t1', '900', '15'],
    ])
    assert rows == [
        ['Sample', 'YS (MPa)', ''],
        ['A 1', '900', '15'],
    ]
