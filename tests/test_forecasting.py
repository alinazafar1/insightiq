"""Tests for the monthly series checks and the revenue forecast.

Small hand-made series are used, so every expected number can be checked by hand.
"""

import numpy as np
import pandas as pd
import pytest

from src.analytics.nl_to_sql import plan_question
from src.analytics.query_runner import run_query
from src.analytics.sql_validator import validate_sql
from src.predictive.forecasting import (
    BASELINE,
    HORIZON,
    MIN_TRAIN,
    backtest_errors,
    forecast_revenue,
    last_value,
    straight_line,
)
from src.predictive.monthly_data import (
    MONTHLY_REVENUE_SQL,
    ForecastDataError,
    MonthlySeries,
    load_monthly_revenue,
    prepare_monthly,
)


def months(n: int, start: str = "2017-01-01") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="MS")


def series(values) -> MonthlySeries:
    return MonthlySeries(pd.Series(values, index=months(len(values)), dtype=float), ())


# ---------- Preparing the monthly series ----------

def test_incomplete_edge_months_are_left_out_and_named():
    values = [5.0] + [1000.0] * 14 + [3.0]  # tiny first and last month
    df = pd.DataFrame({"month": months(16, "2016-12-01"), "revenue": values})
    monthly = prepare_monthly(df)
    assert len(monthly.values) == 14
    assert monthly.left_out == ("Dec 2016", "Mar 2018")
    assert monthly.values.index.freqstr == "MS"


def test_a_missing_month_in_the_middle_is_reported_not_filled():
    df = pd.DataFrame({"month": months(15), "revenue": [1000.0] * 15}).drop(index=6)  # Jul 2017 missing
    with pytest.raises(ForecastDataError, match="Jul 2017"):
        prepare_monthly(df)


def test_too_little_history_is_refused():
    df = pd.DataFrame({"month": months(8), "revenue": [1000.0] * 8})
    with pytest.raises(ForecastDataError, match="Only 8 complete months"):
        prepare_monthly(df)


def test_the_mini_database_is_too_short_to_forecast(olist_db):
    with pytest.raises(ForecastDataError):
        load_monthly_revenue(olist_db)


def test_monthly_sql_passes_the_validator():
    validate_sql(MONTHLY_REVENUE_SQL)


def test_revenue_means_the_same_as_on_the_ai_analyst_page(olist_db):
    ours = run_query(MONTHLY_REVENUE_SQL, db_path=olist_db).df
    rules = run_query(plan_question("How has revenue changed per month?").sql, db_path=olist_db).df
    assert ours["revenue"].tolist() == rules["revenue"].tolist()


# ---------- Simple models (checked by hand) ----------

def test_last_value_repeats_the_last_month():
    assert last_value(pd.Series([1.0, 5.0, 7.0]), 3).tolist() == [7.0, 7.0, 7.0]


def test_straight_line_continues_the_average_change():
    # from 10 to 40 in 3 steps = +10 per month
    assert straight_line(pd.Series([10.0, 20.0, 25.0, 40.0]), 2).tolist() == [50.0, 60.0]


# ---------- Backtesting ----------

def test_backtest_shape_and_errors_by_hand():
    s = pd.Series(np.arange(1.0, 21.0))  # 1, 2, ..., 20
    errors = backtest_errors(s, last_value, horizon=3, min_train=12)
    assert errors.shape == (20 - 3 - 12 + 1, 3)
    # trained on 1..12, forecast 12, 12, 12; actual 13, 14, 15
    assert errors[0].tolist() == [1.0, 2.0, 3.0]


def test_backtest_never_shows_the_model_the_months_it_is_tested_on():
    s = pd.Series(np.arange(20.0))
    seen = []

    def spy(train, horizon):
        seen.append(len(train))
        return np.zeros(horizon)

    backtest_errors(s, spy, horizon=3, min_train=12)
    starts = range(12, 20 - 3 + 1)
    assert seen == list(starts)  # training always stops right before the tested months


# ---------- The forecast ----------

def test_straight_growth_is_found_and_beats_the_baseline():
    result = forecast_revenue(series(100.0 + 10 * np.arange(20)))  # 100, 110, ..., 290
    assert result.chosen == "Straight-line trend"
    assert result.beats_baseline
    assert result.forecast["forecast"].tolist() == [300.0, 310.0, 320.0]
    assert result.forecast["month"].dt.strftime("%b %Y").tolist() == ["Sep 2018", "Oct 2018", "Nov 2018"]


def test_when_nothing_beats_the_baseline_the_baseline_is_shown():
    result = forecast_revenue(series([500.0] * 20))  # flat: every model ties at zero error
    assert result.chosen == BASELINE
    assert not result.beats_baseline
    assert any("No model beat the simple baseline" in note for note in result.notes)


def test_range_is_ordered_and_never_negative():
    rng = np.random.default_rng(0)
    result = forecast_revenue(series(1000 + rng.normal(0, 400, 20)))
    f = result.forecast
    assert (f["low"] >= 0).all()
    assert (f["low"] <= f["high"]).all()
    assert len(f) == HORIZON
    assert result.backtest_points == 20 - HORIZON - MIN_TRAIN + 1


def test_short_history_warns_that_yearly_patterns_are_not_modelled():
    result = forecast_revenue(series([1000.0 + i for i in range(20)]))
    assert any("Yearly patterns" in note for note in result.notes)


def test_a_tie_with_the_baseline_does_not_depend_on_model_order(monkeypatch):
    import src.predictive.forecasting as fc

    reordered = dict(reversed(list(fc.MODELS.items())))  # baseline listed last
    monkeypatch.setattr(fc, "MODELS", reordered)
    result = fc.forecast_revenue(series([500.0] * 20))
    assert result.chosen == BASELINE
    assert not result.beats_baseline
    