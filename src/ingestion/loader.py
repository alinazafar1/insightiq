"""Load uploaded CSV and Excel files into pandas DataFrames, safely.

Every uploaded file is treated as untrusted input: we check its type and
size before parsing, detect its text encoding instead of assuming UTF-8,
and turn every parsing failure into a clear IngestionError.
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from charset_normalizer import from_bytes

import config

logger = logging.getLogger(__name__)

ENCODING_SAMPLE_BYTES = 100_000
CANDIDATE_DELIMITERS = ",;\t|"
PREFERRED_FALLBACK = "cp1252"


class IngestionError(Exception):
    """Raised when an uploaded file cannot be accepted or parsed."""


@dataclass
class DatasetMetadata:
    """Facts about a loaded dataset (never the data itself)."""

    filename: str
    file_type: str
    size_bytes: int
    sha256: str
    n_rows: int
    n_cols: int
    columns: dict[str, str]
    encoding: str | None = None
    delimiter: str | None = None
    sheet_name: str | None = None
    available_sheets: list[str] = field(default_factory=list)


@dataclass
class LoadedDataset:
    """A parsed DataFrame together with its metadata."""

    df: pd.DataFrame
    metadata: DatasetMetadata


def validate_file(filename: str, size_bytes: int) -> str:
    """Check extension and size. Return the lowercase extension."""
    extension = Path(filename).suffix.lower()
    if extension not in config.ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(config.ALLOWED_EXTENSIONS))
        raise IngestionError(
            f"Unsupported file type '{extension or 'none'}'. Allowed: {allowed}."
        )
    if size_bytes == 0:
        raise IngestionError("The file is empty (0 bytes).")
    max_bytes = config.MAX_UPLOAD_MB * 1024 * 1024
    if size_bytes > max_bytes:
        size_mb = size_bytes / (1024 * 1024)
        raise IngestionError(
            f"File is {size_mb:.1f} MB; the limit is {config.MAX_UPLOAD_MB} MB."
        )
    return extension


def detect_encoding(data: bytes) -> str:
    """Return the text encoding of CSV bytes.

    UTF-8 is tried first because it is by far the most common. Only if that
    fails do we ask charset-normalizer to guess from a sample.
    """
    try:
        data.decode("utf-8")
        return "utf-8-sig"  # also strips an Excel-style BOM if present
    except UnicodeDecodeError:
        pass

    encodings = [match.encoding for match in from_bytes(data[:ENCODING_SAMPLE_BYTES])]
    # Western single-byte encodings look almost identical to a detector.
    # When Windows-1252 is a plausible candidate, prefer it over look-alikes.
    # If the detector has no idea (common with tiny files), fall back to it too.
    if not encodings or PREFERRED_FALLBACK in encodings:
        logger.info("Encoding guess: %s (candidates: %s)", PREFERRED_FALLBACK, encodings[:3])
        return PREFERRED_FALLBACK
    logger.info("Encoding guess: %s (candidates: %s)", encodings[0], encodings[:3])
    return encodings[0]


def detect_delimiter(sample_text: str) -> str:
    """Guess the column separator from the first lines of a CSV."""
    try:
        dialect = csv.Sniffer().sniff(sample_text, delimiters=CANDIDATE_DELIMITERS)
        return dialect.delimiter
    except csv.Error:
        return ","


def list_excel_sheets(data: bytes) -> list[str]:
    """Return the sheet names of an .xlsx file."""
    try:
        with pd.ExcelFile(io.BytesIO(data), engine="openpyxl") as workbook:
            return [str(name) for name in workbook.sheet_names]
    except (zipfile.BadZipFile, ValueError, KeyError) as exc:
        raise IngestionError("This is not a valid .xlsx file.") from exc


def _read_csv(data: bytes, encoding: str | None) -> tuple[pd.DataFrame, str, str]:
    if encoding is None:
        encoding = detect_encoding(data)
    else:
        try:
            codecs.lookup(encoding)
        except LookupError as exc:
            raise IngestionError(f"Unknown encoding '{encoding}'.") from exc
    sample_text = data[:ENCODING_SAMPLE_BYTES].decode(encoding, errors="ignore")
    delimiter = detect_delimiter(sample_text)
    try:
        df = pd.read_csv(io.BytesIO(data), encoding=encoding, sep=delimiter)
    except pd.errors.EmptyDataError as exc:
        raise IngestionError("The CSV file has no columns or data.") from exc
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise IngestionError(f"The CSV file could not be parsed: {exc}") from exc
    return df, encoding, delimiter


def _read_excel(data: bytes, sheet_name: str | None) -> tuple[pd.DataFrame, str, list[str]]:
    sheets = list_excel_sheets(data)
    if not sheets:
        raise IngestionError("The Excel file contains no sheets.")
    chosen = sheet_name if sheet_name is not None else sheets[0]
    if chosen not in sheets:
        raise IngestionError(f"Sheet '{chosen}' not found. Available: {sheets}.")
    df = pd.read_excel(io.BytesIO(data), sheet_name=chosen, engine="openpyxl")
    return df, chosen, sheets


def load_dataset(
    data: bytes,
    filename: str,
    sheet_name: str | None = None,
    encoding: str | None = None,
) -> LoadedDataset:
    """Validate and parse an uploaded file.

    Args:
        data: The raw file bytes (e.g. from Streamlit's uploaded_file.getvalue()).
        filename: The original file name, used to determine the file type.
        sheet_name: For Excel files, which sheet to load (default: the first).
        encoding: For CSV files, force a text encoding instead of detecting it.
            Detection can be wrong on very small files, so the UI lets the
            user override it when text looks garbled.

    Raises:
        IngestionError: If the file is rejected or cannot be parsed.
    """
    extension = validate_file(filename, len(data))

    delimiter = chosen_sheet = None
    sheets: list[str] = []
    if extension == ".csv":
        df, encoding, delimiter = _read_csv(data, encoding)
    else:
        encoding = None  # Excel stores text as Unicode internally
        df, chosen_sheet, sheets = _read_excel(data, sheet_name)

    if df.shape[1] == 0:
        raise IngestionError("The file has no columns.")
    if df.shape[0] == 0:
        raise IngestionError("The file has column headers but no data rows.")

    metadata = DatasetMetadata(
        filename=filename,
        file_type=extension.lstrip("."),
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        n_rows=int(df.shape[0]),
        n_cols=int(df.shape[1]),
        columns={str(col): str(dtype) for col, dtype in df.dtypes.items()},
        encoding=encoding,
        delimiter=delimiter,
        sheet_name=chosen_sheet,
        available_sheets=sheets,
    )
    logger.info(
        "Loaded %s: %d rows x %d cols", filename, metadata.n_rows, metadata.n_cols
    )
    return LoadedDataset(df=df, metadata=metadata)