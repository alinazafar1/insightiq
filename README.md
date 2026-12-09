# InsightIQ — Autonomous AI Data Analyst & BI Platform

> 🚧 **Status: MVP in active development (Day 1 of a 7-day build).**
> This README describes only what currently works. It is not production-ready.

InsightIQ turns raw business data (CSV / Excel) into evidence-based insights.
Upload a dataset, and InsightIQ profiles it, cleans it with your approval, and
answers business questions in plain English using **validated, read-only SQL**,
always showing the query and the data behind every claim.

## ✅ What works today

- **Validated file ingestion** for CSV and Excel (`.xlsx`)
  - File type and size checks *before* parsing (default limit: 50 MB)
  - Automatic text-encoding and delimiter detection, with a manual override
  - Multi-sheet Excel support
  - SHA-256 fingerprint of every file, for reproducibility
- **Streamlit Data Workspace**: upload → row/column counts, preview, column types
- **18 automated tests** for the ingestion module (pytest)
- **Exploration notebook** on the Olist dataset: table inventory, primary-key
  analysis, and a demonstration of the join fan-out problem

## 🗺️ Planned (7-day MVP)

Data profiling and quality score · reviewed data cleaning with a log ·
DuckDB analytics and schema intelligence · natural-language-to-SQL with SQLGlot
validation · AI analyst workflow · Plotly visualizations · forecasting,
customer segmentation and anomaly detection · KPI dashboard · PDF reports ·
analysis history.

## 🧰 Tech stack (current)

Python 3.12 · pandas · DuckDB · Streamlit · Plotly · openpyxl ·
charset-normalizer · pytest

## 🚀 Run it locally (Windows)

```bash
git clone https://github.com/alinazafar1/insightiq.git
cd insightiq
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

Run the tests:

```bash
pytest
```

## 📁 Project structure

```text
insightiq/
├── app.py                  # Streamlit UI only (no data logic)
├── config.py               # Settings, overridable with environment variables
├── src/ingestion/loader.py # Validated CSV/Excel loading
├── tests/                  # pytest test suite
├── notebooks/              # Data exploration
└── data/                   # raw/ and processed/ are NOT committed
```

## 🧭 Design principles

- **UI and logic are separate**: `src/` has no Streamlit code, so the UI can be replaced.
- **Uploaded files are untrusted**: validate first, parse second, fail with clear messages.
- **Raw data is never modified**: cleaning will always create a new copy.
- **No invented numbers**: every result must come from the actual data.

## 📊 Dataset

The demo dataset is the **Brazilian E-Commerce Public Dataset by Olist**,
available on [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
under the **CC BY-NC-SA 4.0** license. The data is **not included** in this
repository; download it from Kaggle and extract it to `data/raw/olist/`.

## ⚠️ Known limitations

- Encoding detection can be wrong on very small non-UTF-8 files; the UI offers a manual override.
- CSV columns load as text (e.g. dates); type conversion is planned for the cleaning module.
- Files over the size limit are rejected, but the message is only visible on hover (UX fix planned).

## Current status (Day 4 of 7)

Working now:
- **Data Workspace / Quality / Cleaning:** upload CSV or Excel, profile it, see quality issues, clean it with a logged, reversible plan, export the result.
- **Analytics database:** the Olist e-commerce CSVs are loaded into a local, read-only DuckDB file.
- **AI Analyst:** ask a business question in plain English. Built-in rules answer 13 question types with hand-written, tested SQL; results show a chart, key findings, cautions, assumptions and the exact SQL that ran.
- **Optional AI model:** if one is set up in `.env`, it writes SQL only for questions the rules can't answer. That SQL goes through the same validator. The app works fully without it.
- **Tests:** 206 automated tests (`pytest`), including attack cases for the SQL validator and a fake AI model that returns broken and hostile replies.

Safety design (defense in depth): SQL validator (one SELECT only, allow-listed tables and columns, allow-listed functions), read-only database, no file or network access from SQL, locked settings, timeout and memory limit, row limit. AI-written text is shown as plain text (no links or images). The AI model never sees data rows; every number comes from the database.

## Setup for the AI Analyst

1. Download the Olist dataset (Kaggle, CC BY-NC-SA 4.0) into `data/raw/olist/` (raw data is not committed).
2. Build the database: `python -m src.analytics.database`
3. Optional AI model: copy `.env.example` to `.env` and fill in the values. Never commit `.env`.

## Known limitations

- The built-in rules understand 13 question types only; anything else needs the optional AI model or gets an honest "can't answer".
- The validator checks that AI-written SQL is **safe**, not that it is the **right calculation**; users should read the SQL shown.
- Incomplete months are detected with a simple threshold (below 10% of the typical value); a partly covered last year is not detected.
- The geolocation table and free-text review comments are excluded on purpose.
- This is a portfolio project, not a production system: there is no login, no multi-user support and no monitoring yet.
## Current status (Day 4 of 7)

Working now:
- **Data Workspace / Quality / Cleaning:** upload CSV or Excel, profile it, see quality issues, clean it with a logged, reversible plan, export the result.
- **Analytics database:** the Olist e-commerce CSVs are loaded into a local, read-only DuckDB file.
- **AI Analyst:** ask a business question in plain English. Built-in rules answer 13 question types with hand-written, tested SQL; results show a chart, key findings, cautions, assumptions and the exact SQL that ran.
- **Optional AI model:** if one is set up in `.env`, it writes SQL only for questions the rules can't answer. That SQL goes through the same validator. The app works fully without it.
- **Tests:** 206 automated tests (`pytest`), including attack cases for the SQL validator and a fake AI model that returns broken and hostile replies.

Safety design (defense in depth): SQL validator (one SELECT only, allow-listed tables and columns, allow-listed functions), read-only database, no file or network access from SQL, locked settings, timeout and memory limit, row limit. AI-written text is shown as plain text (no links or images). The AI model never sees data rows; every number comes from the database.

## Setup for the AI Analyst

1. Download the Olist dataset (Kaggle, CC BY-NC-SA 4.0) into `data/raw/olist/` (raw data is not committed).
2. Build the database: `python -m src.analytics.database`
3. Optional AI model: copy `.env.example` to `.env` and fill in the values. Never commit `.env`.

## Known limitations

- The built-in rules understand 13 question types only; anything else needs the optional AI model or gets an honest "can't answer".
- The validator checks that AI-written SQL is **safe**, not that it is the **right calculation**; users should read the SQL shown.
- Incomplete months are detected with a simple threshold (below 10% of the typical value); a partly covered last year is not detected.
- The geolocation table and free-text review comments are excluded on purpose.
- This is a portfolio project, not a production system: there is no login, no multi-user support and no monitoring yet.