"""Central configuration for InsightIQ.

Values can be overridden with environment variables so that limits can be
changed per deployment without editing code.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent

# Read settings from a local .env file if there is one (it is git-ignored).
# Real environment variables win over the file.
load_dotenv(PROJECT_ROOT / ".env", override=False)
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
# INSIGHTIQ_DB_PATH can point the app at another database file, e.g. the demo one.
ANALYTICS_DB_PATH = PROJECT_ROOT / os.getenv("INSIGHTIQ_DB_PATH", "data/processed/olist.duckdb")


# ----- SQL safety limits (Day 3) -----
SQL_MAX_ROWS: int = int(os.getenv("INSIGHTIQ_SQL_MAX_ROWS", "1000"))
SQL_MAX_LENGTH: int = 5000  # characters
SQL_TIMEOUT_SECONDS: float = float(os.getenv("INSIGHTIQ_SQL_TIMEOUT_SECONDS", "10"))
SQL_MEMORY_LIMIT: str = "1GB"  # keeps one query from using all of an 8 GB laptop

# ----- Optional AI model (Day 4) -----
# Off by default: the rule-based engine answers everything without a key.
# Any OpenAI-compatible chat API works (e.g. a free-tier key, or a local Ollama).
LLM_PROVIDER: str = os.getenv("INSIGHTIQ_LLM_PROVIDER", "none").strip().lower()
LLM_BASE_URL: str = os.getenv("INSIGHTIQ_LLM_BASE_URL", "").strip().rstrip("/")
LLM_MODEL: str = os.getenv("INSIGHTIQ_LLM_MODEL", "").strip()
LLM_API_KEY: str = os.getenv("INSIGHTIQ_LLM_API_KEY", "").strip()
LLM_TIMEOUT_SECONDS: float = float(os.getenv("INSIGHTIQ_LLM_TIMEOUT_SECONDS", "20"))

# ----- Public online demo (Day 7) -----
# true on a shared server: each visitor then gets a private, temporary Analysis History.
PUBLIC_DEMO: bool = os.getenv("INSIGHTIQ_PUBLIC_DEMO", "false").strip().lower() == "true"
