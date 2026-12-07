"""Save a cleaned dataset together with everything needed to reproduce it.

Two files are written to data/processed/ (which is never committed to Git):
- <name>__<hash>__cleaned.parquet : the cleaned data. Parquet keeps column
  types (dates stay dates); a CSV would turn them back into text.
- <name>__<hash>__cleaning_log.json : the source file's fingerprint, the
  exact steps requested, and the log of what each step changed.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import config
from src.cleaning.cleaner import CleaningResult, CleaningStep
from src.ingestion.loader import DatasetMetadata


def build_cleaning_record(
    metadata: DatasetMetadata, steps: list[CleaningStep], result: CleaningResult
) -> dict:
    """Everything needed to explain and repeat this cleaning run."""
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "filename": metadata.filename,
            "sha256": metadata.sha256,
            "sheet_name": metadata.sheet_name,
            "encoding": metadata.encoding,
            "rows": metadata.n_rows,
            "columns": metadata.n_cols,
        },
        "steps": [asdict(step) for step in steps],
        "log": [asdict(entry) for entry in result.log],
        "result": {"rows": len(result.df), "columns": len(result.df.columns)},
    }


def save_cleaned_dataset(
    metadata: DatasetMetadata,
    steps: list[CleaningStep],
    result: CleaningResult,
    output_dir: Path = config.PROCESSED_DATA_DIR,
) -> tuple[Path, Path]:
    """Write the cleaned data and its log. Returns (data_path, log_path)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(metadata.filename).stem
    if metadata.sheet_name:
        stem = f"{stem}_{metadata.sheet_name}"
    prefix = f"{stem}__{metadata.sha256[:8]}"

    data_path = output_dir / f"{prefix}__cleaned.parquet"
    log_path = output_dir / f"{prefix}__cleaning_log.json"
    result.df.to_parquet(data_path, index=False)
    record = build_cleaning_record(metadata, steps, result)
    log_path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    return data_path, log_path