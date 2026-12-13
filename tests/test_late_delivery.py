"""Tests for the late-delivery risk model.

The model is tested on made-up orders where we KNOW the answer:
- one where late orders really depend on the customer's state (the model must find it),
- one where lateness is pure chance (the model must NOT pretend to be skilled).
"""

import numpy as np
import pandas as pd
import pytest

from src.analytics.sql_validator import validate_sql
from src.predictive import late_delivery as ld
from src.predictive.late_delivery import (
    CATEGORICAL,
    NEVER_FEATURES,
    NUMERIC,
    ORDERS_SQL,
    ModelDataError,
    drop_unsettled,
    load_orders,
    share_late_in_top,
    time_split,
    train_and_evaluate,
)


def fake_orders(n: int = 4000, signal: bool = True, seed: int = 0) -> pd.DataFrame:
    """Orders over ~1.5 years. With signal, customers in RR are late far more often."""
    rng = np.random.default_rng(seed)
    purchased = pd.Timestamp("2017-01-01") + pd.to_timedelta(np.sort(rng.uniform(0, 550, n)), unit="D")
    state = rng.choice(["SP", "RJ", "MG", "RR"], size=n, p=[0.5, 0.2, 0.2, 0.1])
    late_chance = np.where(state == "RR", 0.5, 0.05) if signal else np.full(n, 0.08)
    late = rng.random(n) < late_chance
    promised = purchased + pd.Timedelta(days=20)
    delivered = promised + pd.to_timedelta(np.where(late, 5, -5), unit="D")
    return pd.DataFrame(
        {
            "purchased_at": purchased,
            "promised_date": promised,
            "delivered_at": delivered,
            "promised_days": 20,
            "items": rng.integers(1, 4, n),
            "sellers": 1,
            "price": rng.uniform(10, 300, n),
            "freight": rng.uniform(5, 40, n),
            "weight_kg": rng.uniform(0.1, 5, n),
            "customer_state": state,
            "seller_state": "SP",
            "same_state": np.where(state == "SP", "yes", "no"),
            "late": late,
        }
    )


# ---------- No leakage ----------


def test_features_never_include_facts_known_only_after_delivery():
    features = set(NUMERIC + CATEGORICAL)
    assert not features & set(NEVER_FEATURES)
    assert not any("deliver" in f or "review" in f or "carrier" in f for f in features)


def test_the_leakage_guard_stops_a_future_edit(monkeypatch):
    monkeypatch.setattr(ld, "NUMERIC", NUMERIC + ["delivered_at"])
    with pytest.raises(ValueError, match="known only after delivery"):
        ld.train_and_evaluate(fake_orders())


def test_orders_sql_passes_the_validator():
    validate_sql(ORDERS_SQL)


# ---------- Splitting and settling ----------


def test_time_split_tests_only_on_newer_orders():
    train, test = time_split(fake_orders(1000), test_share=0.2)
    assert len(train) == 800 and len(test) == 200
    assert train["purchased_at"].max() <= test["purchased_at"].min()


def test_orders_too_new_to_judge_are_left_out():
    df = fake_orders(1000)
    kept, left_out = drop_unsettled(df)
    last_delivery = df["delivered_at"].max()
    assert left_out > 0
    assert (kept["promised_date"] <= last_delivery - pd.Timedelta(days=ld.SETTLE_DAYS)).all()
    assert len(kept) + left_out == len(df)


# ---------- Measuring (checked by hand) ----------


def test_share_late_in_top_by_hand():
    y = np.array([1, 0, 1, 0, 0, 0, 0, 0, 0, 1])
    risk = np.array([0.9, 0.8, 0.7, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.2])
    precision, recall = share_late_in_top(y, risk, top_share=0.3)  # top 3 = orders 0, 1, 2
    assert precision == pytest.approx(2 / 3)
    assert recall == pytest.approx(2 / 3)


# ---------- The model ----------


def test_model_finds_a_real_signal():
    r = train_and_evaluate(fake_orders(signal=True))
    assert r.auc > 0.65  # the best possible here is about 0.72 (only the state carries signal)
    assert r.lift > 2
    assert r.strongest_signals.iloc[0]["feature"] == "customer_state_RR"
    assert r.strongest_signals.iloc[0]["weight"] > 0  # RR means MORE risk


def test_model_does_not_pretend_when_lateness_is_chance():
    r = train_and_evaluate(fake_orders(signal=False))
    assert 0.4 < r.auc < 0.6  # about as good as a coin flip, and the numbers say so
    assert r.lift < 2.5  # small test sets can look lucky; far below the 4-5x of a real signal


def test_baseline_accuracy_is_reported_so_accuracy_cannot_fool_us():
    r = train_and_evaluate(fake_orders())
    assert r.always_on_time_accuracy == pytest.approx(1 - r.late_rate_test)


# ---------- Real database path ----------


def test_orders_load_from_the_database_with_correct_features(olist_db):
    df = load_orders(olist_db)
    assert df["order_id"].tolist() == ["o1"]  # the only delivered order
    row = df.iloc[0]
    assert row["items"] == 2 and row["sellers"] == 1
    assert row["price"] == pytest.approx(39.99)
    assert row["weight_kg"] == pytest.approx(0.925)  # 225 g + 700 g
    assert row["same_state"] == "yes"  # SP customer, SP seller
    assert not row["late"]  # arrived 8 days before the estimate


def test_too_little_data_gives_an_honest_error(olist_db):
    with pytest.raises(ModelDataError):
        train_and_evaluate(load_orders(olist_db))
