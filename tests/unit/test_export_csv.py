"""CSV export must not let scraped text run as a spreadsheet formula."""

import csv
import io

import pytest

from apps.api.app.routers.export import _build_csv


def _cell(value) -> str:
    rows = list(csv.DictReader(io.StringIO(_build_csv([{"v": value}], ["v"]))))
    return rows[0]["v"]


@pytest.mark.parametrize(
    "text",
    [
        '=HYPERLINK("https://evil.example","x")',
        "+1+1",
        "-2+3",
        "@SUM(A1)",
        "\t=1+1",
        "\r=1+1",
        "\n=1+1",
    ],
)
def test_formula_text_is_escaped(text):
    assert _build_csv([{"v": text}], ["v"]).split("\r\n", 1)[1].lstrip('"')[0] == "'"


def test_list_that_starts_with_a_formula_is_escaped():
    assert _cell(["=1+1", "ok"]) == "'=1+1; ok"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("I wish = existed", "I wish = existed"), (-0.75, "-0.75"), (-3, "-3")],
)
def test_ordinary_text_and_numbers_are_unchanged(value, expected):
    assert _cell(value) == expected
