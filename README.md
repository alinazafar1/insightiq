# InsightIQ — Autonomous AI Data Analyst & BI Platform

> 🚧 **Status: MVP in active development (Day 6 of a 7-day build).**
> This README describes only what currently works. It is a portfolio project, not a production system.

InsightIQ turns raw business data into evidence-based insights. It profiles and
cleans uploaded files with your approval, answers business questions in plain
English using **validated, read-only SQL**, and shows the query and the data
behind every number.

## ✅ What works today

- **Data Workspace, Quality and Cleaning:** upload CSV or Excel, profile it, see quality issues, clean it with a logged, reversible plan, and export the result.
- **Analytics database:** the Olist e-commerce CSVs are loaded into a local, read-only DuckDB file.
- **Overview dashboard (home page):** 6 headline KPIs with a definition for each, a period filter (all years or one year), a warning when a year is only partly covered, and 4 main charts. The charts use the same checked SQL as the AI Analyst, and tests check that both pages give the same numbers.
- **Report download:** the Overview as a Markdown file with the KPIs and their definitions, the chart data, the findings and the SQL behind every number.
- **AI Analyst:** ask a business question in plain English. Built-in rules answer 13 question types with hand-written, tested SQL; results show a chart, key findings, cautions, assumptions and the exact SQL that ran.
- **Optional AI model:** if one is set up in `.env`, it writes SQL only for questions the rules can't answer. That SQL goes through the same validator. The app works fully without it.
- **Analysis History:** every answered question is saved in a local SQLite file (last 200), with search, a filter by who answered it, and "run again" (the saved SQL is validated again before it runs).
- **Predictive Analytics:** a 3-month revenue forecast chosen by backtesting against a simple baseline (with an error-based range), and a late-delivery risk model tested on newer orders than it learned from, explained in plain language with its limits.
- **Tests:** 271 automated tests (`pytest`), including attack cases for the SQL validator, a fake AI model that returns broken and hostile replies, hand-checked KPI values, and ML tests on data with a known answer (real signal vs pure chance).

## 🛡️ Safety design (defense in depth)

- **SQL validator:** one `SELECT` only, allow-listed tables, columns and functions; anything else is refused before it reaches the database.
- **Read-only database** with locked settings, no file or network access from SQL, a timeout, a memory limit and a row limit.
- **Untrusted text stays text:** questions, AI-written text and text from the data are shown on the AI Analyst, History and report pages as plain text (no links or images), and questions are saved with parameterized SQLite queries (no SQL injection).
- **The AI model never sees data rows;** every number comes from the database, never from the model.
- **No secrets in the code:** settings come from `.env`, which is never committed (`.env.example` shows the format).

## 🧰 Tech stack

Python 3.12 · pandas · NumPy · DuckDB · SQLite · SQLGlot · Streamlit · Plotly ·
scikit-learn · statsmodels · python-dotenv · pytest

## 🚀 Run it locally (Windows)

```bash
git clone https://github.com/alinazafar1/insightiq.git
cd insightiq
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

1. Download the Olist dataset (see **Dataset** below) into `data/raw/olist/`.
2. Build the analytics database: `python -m src.analytics.database`
3. Optional AI model: copy `.env.example` to `.env` and fill in the values. Never commit `.env`.
4. Start the app: `streamlit run app.py`

Run the tests:

```bash
python -m pytest -q
```

## 📁 Project structure

```text
insightiq/
├── app.py              # Navigation only (no data logic)
├── config.py           # Settings, overridable with environment variables / .env
├── src/
│   ├── ingestion/      # Validated CSV/Excel loading
│   ├── profiling/      # Data profile and quality checks
│   ├── cleaning/       # Reviewed, logged cleaning and export
│   ├── analytics/      # DuckDB, SQL validator, question -> SQL, insights, KPIs, report, history
│   ├── llm/            # Optional AI model provider (OpenAI-compatible)
│   └── predictive/     # Revenue forecast and late-delivery risk model
├── ui/                 # One Streamlit file per page
├── tests/              # pytest test suite
├── notebooks/          # Data exploration
└── data/               # raw/ and processed/ are NOT committed
```

## 🧭 Design principles

- **UI and logic are separate:** `src/` has no Streamlit code, so the UI can be replaced.
- **One source of truth:** the dashboard, the report and the AI Analyst use the same checked SQL.
- **Uploaded files are untrusted:** validate first, parse second, fail with clear messages.
- **Raw data is never modified:** cleaning always creates a new copy.
- **No invented numbers:** every result comes from the actual data, and "no data" is never shown as 0.

## 📊 Dataset

The demo dataset is the **Brazilian E-Commerce Public Dataset by Olist**,
available on [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
under the **CC BY-NC-SA 4.0** license. The data is **not included** in this
repository; download it from Kaggle and extract it to `data/raw/olist/`.

## ⚠️ Known limitations

- The built-in rules understand 13 question types only; anything else needs the optional AI model or gets an honest "can't answer".
- The validator checks that AI-written SQL is **safe**, not that it is the **right calculation**; users should read the SQL shown.
- The Overview and the report flag partly covered years (2016 and 2018 in this data). On the AI Analyst page, incomplete months are detected with a simple threshold (below 10% of the typical value), but a partly covered year is not.
- The geolocation table and free-text review comments are excluded on purpose.
- Analysis History is stored on one computer for one user; there is no login, no multi-user support and no monitoring yet.
- Reports are Markdown files (no PDF yet) and contain tables, not chart images.
- Forecasting uses 20 months of history: yearly patterns such as the November peak are not modelled, and on this data the simple baseline beat the other methods.
- The late-delivery model ranks risk; most flagged orders still arrive on time, and the late rate changed between the training and test periods.
- Model weights show what the model relies on, not what causes delays.
- Encoding detection can be wrong on very small non-UTF-8 files; the upload page offers a manual override.