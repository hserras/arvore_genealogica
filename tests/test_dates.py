import pytest

from app.dates import format_date, input_text, parse_date


@pytest.mark.parametrize(
    "text, qual, d1, d2",
    [
        ("1920", None, "1920", None),
        ("05/1920", None, "1920-05", None),
        ("13/05/1920", None, "1920-05-13", None),
        ("1920-05-13", None, "1920-05-13", None),
        ("c. 1920", "about", "1920", None),
        ("~1920", "about", "1920", None),
        ("Antes de 1920", "before", "1920", None),
        ("before 1920", "before", "1920", None),
        ("depois de 05/1920", "after", "1920-05", None),
        ("Entre 1900 e 1910", "between", "1900", "1910"),
        ("between 1900 and 05/1910", "between", "1900", "1910-05"),
    ],
)
def test_parse_valid(text, qual, d1, d2):
    parsed = parse_date(text)
    assert (parsed.qual, parsed.d1, parsed.d2) == (qual, d1, d2)


@pytest.mark.parametrize(
    "text", ["abc", "31/02/1920", "13/13/1920", "0000", "c.", "entre 1910 e 1900", "1920/05"]
)
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_date(text)


def test_empty_is_none():
    assert parse_date("") is None
    assert parse_date("   ") is None


def test_sort_key_orders_partial_dates():
    assert parse_date("1920").sort_key < parse_date("05/1920").sort_key < parse_date("13/05/1920").sort_key


@pytest.mark.parametrize("text", ["13/05/1920", "c. 1920", "antes de 05/1920", "entre 1900 e 1910"])
def test_input_text_round_trips(text):
    parsed = parse_date(text)
    assert input_text(parsed.qual, parsed.d1, parsed.d2) == text


def test_format_is_localised():
    assert format_date("between", "1900", "1910", "pt") == "entre 1900 e 1910"
    assert format_date("between", "1900", "1910", "en") == "between 1900 and 1910"
