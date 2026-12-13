"""Forecast monthly revenue a few months ahead, and say how much to trust it.

Honesty rules:
- Every model is compared with a simple baseline ("next month = last month").
  If no model beats it, we say so and show the baseline.
- Accuracy is measured by backtesting: pretend we are at an earlier month,
  forecast the next months we already know, and measure the error.
  The model never sees the months it is tested on.
- The range around the forecast comes from those past errors, not from a guess.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from src.predictive.monthly_data import MIN_MONTHS, MonthlySeries

HORIZON = 3  # months ahead
MIN_TRAIN = MIN_MONTHS  # each backtest model learns from at least this many months
RANGE_LOW, RANGE_HIGH = 0.10, 0.90  # an 80% range
BASELINE = "Last month repeated (baseline)"
SEASONAL_MIN_MONTHS = 24  # need two full years to learn a yearly pattern

Model = Callable[[pd.Series, int], np.ndarray]


def last_value(history: pd.Series, horizon: int) -> np.ndarray:
    return np.repeat(float(history.iloc[-1]), horizon)


def straight_line(history: pd.Series, horizon: int) -> np.ndarray:
    """Continue the average month-to-month change from first to last month."""
    slope = (history.iloc[-1] - history.iloc[0]) / (len(history) - 1)
    return float(history.iloc[-1]) + slope * np.arange(1, horizon + 1)


def holt_damped(history: pd.Series, horizon: int) -> np.ndarray:
    """Holt's method: learns a level and a trend; 'damped' makes the trend fade out."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # small samples often trigger optimiser warnings
        fit = ExponentialSmoothing(history, trend="add", damped_trend=True, initialization_method="estimated").fit()
        return np.asarray(fit.forecast(horizon), dtype=float)


MODELS: dict[str, Model] = {
    BASELINE: last_value,
    "Straight-line trend": straight_line,
    "Holt (damped trend)": holt_damped,
}


def backtest_errors(series: pd.Series, model: Model, horizon: int = HORIZON, min_train: int = MIN_TRAIN) -> np.ndarray:
    """Errors (actual - forecast) from every possible past starting point.

    Row = one starting point, column = months ahead (1, 2, 3).
    """
    rows = []
    for end in range(min_train, len(series) - horizon + 1):
        train, actual = series.iloc[:end], series.iloc[end : end + horizon]
        rows.append(actual.to_numpy() - model(train, horizon))
    return np.array(rows)


@dataclass(frozen=True)
class ForecastResult:
    history: pd.Series
    forecast: pd.DataFrame  # month, forecast, low, high
    chosen: str
    scores: pd.DataFrame  # model, average error, average % error
    beats_baseline: bool
    backtest_points: int
    left_out: tuple[str, ...]
    notes: tuple[str, ...]


def forecast_revenue(monthly: MonthlySeries, horizon: int = HORIZON) -> ForecastResult:
    series = monthly.values
    # The real values the backtests tried to forecast (same shape as the errors).
    actual = backtest_errors(series, lambda train, h: np.zeros(h), horizon)
    errors, rows = {}, []
    for name, model in MODELS.items():
        e = backtest_errors(series, model, horizon)
        errors[name] = e
        rows.append(
            {
                "model": name,
                "average_error": float(np.mean(np.abs(e))),
                "average_pct_error": float(np.mean(np.abs(e) / actual) * 100),
            }
        )
    scores = pd.DataFrame(rows).sort_values("average_error").reset_index(drop=True)

    best = scores.iloc[0]
    baseline_error = scores.set_index("model").loc[BASELINE, "average_error"]
    # A model must be strictly better than the baseline; on a tie the simple one wins.
    beats_baseline = best["model"] != BASELINE and best["average_error"] < baseline_error
    chosen = best["model"] if beats_baseline else BASELINE

    point = MODELS[chosen](series, horizon)
    e = errors[chosen]
    low = point + np.quantile(e, RANGE_LOW, axis=0)
    high = point + np.quantile(e, RANGE_HIGH, axis=0)
    months = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    forecast = pd.DataFrame(
        {
            "month": months,
            "forecast": point.round(2),
            "low": np.clip(low, 0, None).round(2),
            "high": high.round(2),
        }
    )

    notes = [
        f"Accuracy comes from {len(e)} backtests on months the model had not seen; "
        "with this little history the range is rough.",
        "The range shows where 8 of 10 past forecasts landed; the real value can still fall outside it.",
    ]
    if len(series) < SEASONAL_MIN_MONTHS:
        notes.append(
            f"Yearly patterns (e.g. the November sales peak) are not modelled: that needs at least "
            f"{SEASONAL_MIN_MONTHS} complete months, and there are {len(series)}."
        )
    if not beats_baseline:
        notes.append("No model beat the simple baseline, so the baseline is shown.")

    return ForecastResult(
        history=series,
        forecast=forecast,
        chosen=chosen,
        scores=scores,
        beats_baseline=beats_baseline,
        backtest_points=len(e),
        left_out=monthly.left_out,
        notes=tuple(notes),
    )


if __name__ == "__main__":
    from src.predictive.monthly_data import load_monthly_revenue

    result = forecast_revenue(load_monthly_revenue())
    print("Backtest (lower error is better):")
    print(result.scores.round(2).to_string(index=False))
    print(f"\nChosen: {result.chosen} | beats baseline: {result.beats_baseline}")
    print("\nForecast:")
    shown = result.forecast.assign(month=result.forecast["month"].dt.strftime("%b %Y"))
    print(shown.to_string(index=False))
    print("\nNotes:")
    for note in result.notes:
        print(" -", note)
