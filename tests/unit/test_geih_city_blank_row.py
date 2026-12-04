from __future__ import annotations

import pandas as pd
import pytest

from icml.informality.extract_annexes import extract_new


def _inputs():
    cities = []
    for city in ["Montería", *[f"City {i}" for i in range(24)]]:
        cities.extend(
            [
                [city, "Población ocupada", *[100.0] * 68],
                [None, "Formal", *[60.0] * 68],
                [None, "Informal", *[40.0] * 68],
            ]
        )
    national = []
    for name in [
        "Total nacional",
        "Cabeceras",
        "Centros poblados y rural disperso",
    ]:
        national.extend(
            [
                [name],
                ["Población ocupada", *[100.0] * 68],
                ["Formal", *[60.0] * 68],
                ["Informal", *[40.0] * 68],
            ]
        )
    return cities, national


def test_ignores_one_empty_row_without_changing_any_observations():
    cities, national = _inputs()
    expected = extract_new(cities, national)
    cities.insert(2, [None] * 70)
    pd.testing.assert_frame_equal(extract_new(cities, national), expected)


@pytest.mark.parametrize("intervening_value", [0, "Nota", " "])
def test_keeps_geih_structure_gate_if_row_has_any_value(intervening_value):
    cities, national = _inputs()
    cities.insert(2, [None, None, intervening_value, *[None] * 67])
    with pytest.raises(ValueError, match="structure changed at row 1"):
        extract_new(cities, national)


def test_keeps_geih_structure_gate_if_informal_label_is_missing():
    cities, national = _inputs()
    cities[2][1] = "Unlabeled measure"
    cities.insert(2, [None] * 70)
    with pytest.raises(ValueError, match="structure changed at row 1"):
        extract_new(cities, national)
