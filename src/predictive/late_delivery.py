"""Which orders are at risk of arriving late? A model, tested honestly.

Honesty rules:
- Only facts known when the order is placed are used (no leakage): the actual
  delivery date, the carrier date and the review score happen later, so they
  are never features.
- The model learns from older orders and is tested on newer ones (time split),
  like it would be used in real life.
- It is compared with baselines: "everything is on time" and a random pick.
  Accuracy alone is misleading when only a few orders are late, so we report
  how many of the riskiest orders really were late.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

import config
from src.analytics.query_runner import run_query

MAX_ORDERS = 200_000  # more than Olist's ~96k delivered orders; keeps memory bounded
TEST_SHARE = 0.20  # the newest 20% of orders are kept for testing
TOP_SHARE = 0.10  # "check the riskiest 10% of orders"
SETTLE_DAYS = 30  # orders promised within 30 days of the data's end may not have arrived yet
MIN_LATE_IN_TEST = 30

NUMERIC = ["promised_days", "items", "sellers", "price", "freight", "weight_kg"]
CATEGORICAL = ["customer_state", "seller_state", "same_state"]
NEVER_FEATURES = ("delivered_at", "late")  # known only after delivery

# Every column is known at purchase time, except delivered_at and late (the answer).
ORDERS_SQL = """
WITH order_items_summary AS (
    SELECT i.order_id,
           COUNT(*) AS items,
           COUNT(DISTINCT i.seller_id) AS sellers,
           SUM(i.price) AS price,
           SUM(i.freight_value) AS freight,
           SUM(COALESCE(p.product_weight_g, 0)) / 1000.0 AS weight_kg,
           MAX(s.seller_state) AS seller_state
    FROM order_items i
    JOIN sellers s ON s.seller_id = i.seller_id
    LEFT JOIN products p ON p.product_id = i.product_id
    GROUP BY i.order_id
)
SELECT o.order_id,
       o.order_purchase_timestamp AS purchased_at,
       o.order_estimated_delivery_date AS promised_date,
       o.order_delivered_customer_date AS delivered_at,
       date_diff('day', o.order_purchase_timestamp, o.order_estimated_delivery_date) AS promised_days,
       c.customer_state,
       t.seller_state,
       t.items, t.sellers, t.price, t.freight, t.weight_kg,
       CAST(o.order_delivered_customer_date AS DATE) > CAST(o.order_estimated_delivery_date AS DATE) AS late
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN order_items_summary t ON t.order_id = o.order_id
WHERE o.order_delivered_customer_date IS NOT NULL
ORDER BY o.order_purchase_timestamp
"""


class ModelDataError(Exception):
    """Not enough suitable data to train and test the model (the message says why)."""


def load_orders(db_path: Path = config.ANALYTICS_DB_PATH) -> pd.DataFrame:
    df = run_query(ORDERS_SQL, db_path=db_path, max_rows=MAX_ORDERS).df
    for column in ("purchased_at", "promised_date", "delivered_at"):
        df[column] = pd.to_datetime(df[column])
    df["late"] = df["late"].astype(bool)
    df["same_state"] = np.where(df["customer_state"] == df["seller_state"], "yes", "no")
    return df


def drop_unsettled(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Leave out orders that were still too new to know if they would be late.

    Near the end of the data, late orders often have not arrived yet, so only
    the on-time ones appear. Keeping them would make the newest weeks look
    better than they were.
    """
    cutoff = df["delivered_at"].max() - pd.Timedelta(days=SETTLE_DAYS)
    kept = df[df["promised_date"] <= cutoff]
    return kept, len(df) - len(kept)


def time_split(df: pd.DataFrame, test_share: float = TEST_SHARE) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Older orders train, newer orders test. Never shuffled."""
    ordered = df.sort_values("purchased_at").reset_index(drop=True)
    cut = int(len(ordered) * (1 - test_share))
    return ordered.iloc[:cut], ordered.iloc[cut:]


def build_model() -> Pipeline:
    numeric = Pipeline(
        [
            ("log", FunctionTransformer(np.log1p, feature_names_out="one-to-one")),  # prices and weights are skewed
            ("scale", StandardScaler()),
        ]
    )
    states = OneHotEncoder(handle_unknown="ignore", min_frequency=30)  # rare states grouped together
    features = ColumnTransformer([("numeric", numeric, NUMERIC), ("categories", states, CATEGORICAL)])
    model = LogisticRegression(max_iter=2000, class_weight="balanced")  # late orders are rare: weigh them up
    return Pipeline([("features", features), ("model", model)])


def share_late_in_top(y_true: np.ndarray, risk: np.ndarray, top_share: float = TOP_SHARE) -> tuple[float, float]:
    """Of the riskiest `top_share` of orders: what share was late, and what share of all late orders was caught."""
    n = max(1, int(round(len(risk) * top_share)))
    top = np.argsort(-risk, kind="stable")[:n]
    hits = y_true[top].sum()
    return hits / n, hits / max(1, y_true.sum())


@dataclass(frozen=True)
class LateDeliveryResult:
    train_orders: int
    test_orders: int
    test_period: str
    left_out_unsettled: int
    late_rate_train: float
    late_rate_test: float
    always_on_time_accuracy: float
    auc: float
    top_precision: float  # share of flagged orders that were really late
    top_recall: float  # share of all late orders that were flagged
    lift: float  # top_precision / late_rate_test (1.0 = no better than random)
    strongest_signals: pd.DataFrame  # feature, weight (positive = more risk)
    model: Pipeline
    notes: tuple[str, ...]


def train_and_evaluate(df: pd.DataFrame) -> LateDeliveryResult:
    leaks = set(NEVER_FEATURES) & set(NUMERIC + CATEGORICAL)
    if leaks:  # a guard against future edits
        raise ValueError(f"Columns known only after delivery cannot be features: {sorted(leaks)}")

    settled, unsettled = drop_unsettled(df)
    train, test = time_split(settled)
    if train["late"].nunique() < 2 or test["late"].sum() < MIN_LATE_IN_TEST:
        raise ModelDataError(
            f"Not enough late orders to train and test fairly (need at least {MIN_LATE_IN_TEST} in the test period)."
        )

    model = build_model()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(train[NUMERIC + CATEGORICAL], train["late"])
    risk = model.predict_proba(test[NUMERIC + CATEGORICAL])[:, 1]
    y = test["late"].to_numpy()

    late_rate = float(y.mean())
    precision, recall = share_late_in_top(y, risk)
    names = model.named_steps["features"].get_feature_names_out()
    weights = model.named_steps["model"].coef_[0]
    signals = (
        pd.DataFrame({"feature": names, "weight": weights})
        .assign(feature=lambda d: d["feature"].str.replace(r"^(numeric|categories)__", "", regex=True))
        .reindex(columns=["feature", "weight"])
        .loc[lambda d: d["weight"].abs().sort_values(ascending=False).index]
        .head(8)
        .reset_index(drop=True)
    )

    notes = [
        "Only facts known when the order is placed are used; the delivery date and reviews are never inputs.",
        f"Trained on older orders and tested on the newest {TEST_SHARE:.0%}, so the test is like using it for real.",
        "A risk score ranks orders; it does not prove that any single order will be late.",
        "Weights show what the model relies on, not what causes delays.",
    ]
    if unsettled:
        notes.append(f"{unsettled:,} of the newest orders were left out because they may not have arrived yet.")
    if abs(late_rate - train["late"].mean()) > 0.5 * train["late"].mean():
        notes.append(
            "The late rate in the test period differs a lot from the training period; results may not hold later."
        )

    return LateDeliveryResult(
        train_orders=len(train),
        test_orders=len(test),
        test_period=f"{test['purchased_at'].min():%b %Y} to {test['purchased_at'].max():%b %Y}",
        left_out_unsettled=unsettled,
        late_rate_train=float(train["late"].mean()),
        late_rate_test=late_rate,
        always_on_time_accuracy=1 - late_rate,
        auc=float(roc_auc_score(y, risk)),
        top_precision=float(precision),
        top_recall=float(recall),
        lift=float(precision / late_rate) if late_rate else float("nan"),
        strongest_signals=signals,
        model=model,
        notes=tuple(notes),
    )


if __name__ == "__main__":
    import sys

    db = Path(sys.argv[1]) if len(sys.argv) > 1 else config.ANALYTICS_DB_PATH
    r = train_and_evaluate(load_orders(db))
    print(f"Train orders: {r.train_orders:,} | test orders: {r.test_orders:,} ({r.test_period})")
    print(f"Left out (may not have arrived yet): {r.left_out_unsettled:,}")
    print(f"Late rate: train {r.late_rate_train:.1%} | test {r.late_rate_test:.1%}")
    print(
        f"\nBaseline 'everything on time' accuracy: {r.always_on_time_accuracy:.1%}  (looks great, catches 0 late orders)"
    )
    print(f"Model ranking quality (AUC, 0.5 = random): {r.auc:.3f}")
    print(
        f"Riskiest {TOP_SHARE:.0%} of test orders: {r.top_precision:.1%} were late "
        f"(random pick: {r.late_rate_test:.1%}, {r.lift:.1f}x better); "
        f"they include {r.top_recall:.1%} of all late orders"
    )
    print("\nStrongest signals (positive = more risk):")
    print(r.strongest_signals.round(3).to_string(index=False))
    print("\nNotes:")
    for note in r.notes:
        print(" -", note)
