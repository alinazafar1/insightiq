"""Tests for src.ingestion.loader.

All test files are built in memory as bytes, so the tests need no data
files on disk and run in well under a second.
"""

import io

import pandas as pd
import pytest

import config
from src.ingestion.loader import IngestionError, load_dataset

# ---------- Helpers ----------


def make_csv(text: str, encoding: str = "utf-8") -> bytes:
    """Encode CSV text to bytes, like a file read from disk."""
    return text.encode(encoding)


def make_xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    """Build an .xlsx file in memory with one sheet per dict entry."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    return buffer.getvalue()


# ---------- CSV: happy paths ----------


def test_load_simple_utf8_csv():
    data = make_csv("id,city,amount\n1,Lahore,10.5\n2,Karachi,20\n")

    result = load_dataset(data, "sales.csv")

    assert result.metadata.n_rows == 2
    assert result.metadata.n_cols == 3
    assert result.metadata.encoding == "utf-8-sig"
    assert result.metadata.delimiter == ","
    assert result.df["amount"].sum() == pytest.approx(30.5)


def test_semicolon_delimiter_is_detected():
    data = make_csv("id;city\n1;Lahore\n2;Karachi\n")

    result = load_dataset(data, "sales.csv")

    assert result.metadata.delimiter == ";"
    assert list(result.df.columns) == ["id", "city"]


def test_excel_bom_is_removed_from_first_column_name():
    data = make_csv("\ufeffid,name\n1,a\n")

    result = load_dataset(data, "bom.csv")

    assert list(result.df.columns) == ["id", "name"]


def test_latin1_csv_is_decoded_correctly():
    rows = "".join(f"{i},São Paulo,Goiânia\n" for i in range(200))
    data = make_csv("id,city,other\n" + rows, encoding="latin-1")

    result = load_dataset(data, "latin.csv")

    assert result.metadata.encoding == "cp1252"
    assert result.df.loc[0, "city"] == "São Paulo"


def test_encoding_override_is_used():
    data = make_csv("id,city\n1,São Paulo\n", encoding="latin-1")

    result = load_dataset(data, "tiny.csv", encoding="latin-1")

    assert result.df.loc[0, "city"] == "São Paulo"
    assert result.metadata.encoding == "latin-1"


def test_same_file_gives_same_hash_and_different_file_does_not():
    a = make_csv("x\n1\n")
    b = make_csv("x\n2\n")

    hash_a1 = load_dataset(a, "a.csv").metadata.sha256
    hash_a2 = load_dataset(a, "a_copy.csv").metadata.sha256
    hash_b = load_dataset(b, "b.csv").metadata.sha256

    assert hash_a1 == hash_a2
    assert hash_a1 != hash_b


# ---------- Excel ----------


def test_excel_loads_first_sheet_by_default():
    data = make_xlsx(
        {
            "Sales": pd.DataFrame({"amount": [1, 2, 3]}),
            "Customers": pd.DataFrame({"name": ["a"]}),
        }
    )

    result = load_dataset(data, "book.xlsx")

    assert result.metadata.sheet_name == "Sales"
    assert result.metadata.available_sheets == ["Sales", "Customers"]
    assert result.metadata.n_rows == 3


def test_excel_loads_requested_sheet():
    data = make_xlsx(
        {
            "Sales": pd.DataFrame({"amount": [1, 2, 3]}),
            "Customers": pd.DataFrame({"name": ["a"]}),
        }
    )

    result = load_dataset(data, "book.xlsx", sheet_name="Customers")

    assert list(result.df.columns) == ["name"]
    assert result.metadata.n_rows == 1


def test_excel_missing_sheet_raises():
    data = make_xlsx({"Sales": pd.DataFrame({"amount": [1]})})

    with pytest.raises(IngestionError, match="not found"):
        load_dataset(data, "book.xlsx", sheet_name="Nope")


# ---------- Rejections ----------


@pytest.mark.parametrize(
    ("filename", "data", "expected_message"),
    [
        ("notes.txt", b"hello", "Unsupported file type"),
        ("noextension", b"hello", "Unsupported file type"),
        ("empty.csv", b"", "empty"),
        ("headers_only.csv", b"a,b,c\n", "no data rows"),
        ("blank_lines.csv", b"\n\n", "no columns"),
        ("broken.csv", b"a,b\n1,2\n3,4,5\n", "could not be parsed"),
        ("fake.xlsx", b"this is not excel", "not a valid .xlsx"),
    ],
)
def test_invalid_files_are_rejected(filename, data, expected_message):
    with pytest.raises(IngestionError, match=expected_message):
        load_dataset(data, filename)


def test_unknown_encoding_override_is_rejected():
    with pytest.raises(IngestionError, match="Unknown encoding"):
        load_dataset(b"a\n1\n", "x.csv", encoding="not-a-real-encoding")


def test_file_over_size_limit_is_rejected(monkeypatch):
    # Pretend the limit is 1 MB, then send 2 MB. No real big file needed.
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    data = b"a\n" + b"1\n" * (1024 * 1024)

    with pytest.raises(IngestionError, match="limit is 1 MB"):
        load_dataset(data, "big.csv")
