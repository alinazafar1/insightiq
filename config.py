"""Central configuration for InsightIQ.

Values can be overridden with environment variables so that limits can be
changed per deployment without editing code.
"""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
SAMPLE_DATA_DIR = DATA_DIR / "sample"
REPORTS_DIR = PROJECT_ROOT / "reports"

# ----- Upload limits -----
MAX_UPLOAD_MB: int = int(os.getenv("INSIGHTIQ_MAX_UPLOAD_MB", "50"))
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".csv", ".xlsx"})
PREVIEW_ROWS: int = 10


# ----- Analytics database (Day 3) -----
OLIST_RAW_DIR = RAW_DATA_DIR / "olist"
ANALYTICS_DB_PATH = PROCESSED_DATA_DIR / "olist.duckdb"


# ----- SQL safety limits (Day 3) -----
SQL_MAX_ROWS: int = int(os.getenv("INSIGHTIQ_SQL_MAX_ROWS", "1000"))
SQL_MAX_LENGTH: int = 5000  # characters
SQL_TIMEOUT_SECONDS: float = float(os.getenv("INSIGHTIQ_SQL_TIMEOUT_SECONDS", "10"))
SQL_MEMORY_LIMIT: str = "1GB"  # keeps one query from using all of an 8 GB laptop