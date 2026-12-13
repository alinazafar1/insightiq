"""Demo database: SYNTHETIC data with the same shape as the Olist dataset.

Why this exists
- The real Olist data (Kaggle, CC BY-NC-SA 4.0) is never committed to this repo,
  so an online copy of the app has no data to show.
- This module invents orders that LOOK like Olist (same tables, columns, types,
  date range and rough patterns), so every page can be tried online.

The numbers are made up. The app shows a "demo data" notice whenever this
database is in use, so nobody mistakes them for real business results.

It is reproducible: the same seed always gives exactly the same database.

Run it from the project root to build a demo copy you can look at:
    python -m src.analytics.demo_data
"""

from __future__ import annotations

import csv
import math
import random
import tempfile
from datetime import datetime, timedelta
from itertools import accumulate
from pathlib import Path

import duckdb

import config
from src.analytics.database import OLIST_FILES, build_olist_database
from src.analytics.query_runner import open_readonly_connection

DEMO_SEED = 2026
DEMO_SCALE = 0.25  # about a quarter of the real order volume: small and fast to build
DEMO_DB_PATH = config.PROCESSED_DATA_DIR / "demo_olist.duckdb"
MARKER_TABLE = "demo_info"  # its presence marks a database as synthetic (not in the query allow-list)

# Orders per month in the real dataset (rounded); multiplied by DEMO_SCALE.
# The thin months at both ends are kept on purpose: the app must handle them.
MONTHLY_ORDERS: dict[str, int] = {
    "2016-09": 4,
    "2016-10": 320,
    "2016-12": 4,
    "2017-01": 800,
    "2017-02": 1780,
    "2017-03": 2680,
    "2017-04": 2400,
    "2017-05": 3700,
    "2017-06": 3250,
    "2017-07": 4030,
    "2017-08": 4330,
    "2017-09": 4280,
    "2017-10": 4630,
    "2017-11": 7540,
    "2017-12": 5670,
    "2018-01": 7270,
    "2018-02": 6730,
    "2018-03": 7210,
    "2018-04": 6940,
    "2018-05": 6870,
    "2018-06": 6170,
    "2018-07": 6290,
    "2018-08": 6510,
    "2018-09": 16,
    "2018-10": 4,
}

# state: (weight among customers, distance band from Sao Paulo, latitude, longitude, cities)
STATES: dict[str, tuple[float, int, float, float, tuple[str, ...]]] = {
    "SP": (42.0, 0, -23.5, -46.6, ("sao paulo", "campinas", "guarulhos", "santos", "sorocaba")),
    "RJ": (12.9, 1, -22.9, -43.2, ("rio de janeiro", "niteroi", "nova iguacu")),
    "MG": (11.7, 1, -19.9, -43.9, ("belo horizonte", "uberlandia", "juiz de fora")),
    "RS": (5.5, 2, -30.0, -51.2, ("porto alegre", "caxias do sul")),
    "PR": (5.1, 1, -25.4, -49.3, ("curitiba", "londrina", "maringa")),
    "SC": (3.7, 2, -27.6, -48.5, ("florianopolis", "joinville", "blumenau")),
    "BA": (3.4, 3, -12.9, -38.5, ("salvador", "feira de santana")),
    "DF": (2.2, 2, -15.8, -47.9, ("brasilia",)),
    "GO": (2.0, 2, -16.7, -49.3, ("goiania", "anapolis")),
    "ES": (2.0, 2, -20.3, -40.3, ("vitoria", "vila velha")),
    "PE": (1.7, 3, -8.1, -34.9, ("recife", "olinda")),
    "CE": (1.3, 4, -3.7, -38.5, ("fortaleza",)),
    "PA": (1.0, 4, -1.5, -48.5, ("belem",)),
    "MT": (0.9, 3, -15.6, -56.1, ("cuiaba",)),
    "MA": (0.8, 4, -2.5, -44.3, ("sao luis",)),
    "MS": (0.7, 2, -20.5, -54.6, ("campo grande",)),
    "PB": (0.5, 4, -7.1, -34.9, ("joao pessoa",)),
    "PI": (0.5, 4, -5.1, -42.8, ("teresina",)),
    "RN": (0.5, 4, -5.8, -35.2, ("natal",)),
    "AL": (0.4, 4, -9.7, -35.7, ("maceio",)),
    "SE": (0.35, 4, -10.9, -37.1, ("aracaju",)),
    "TO": (0.3, 4, -10.2, -48.3, ("palmas",)),
    "RO": (0.25, 5, -8.8, -63.9, ("porto velho",)),
    "AM": (0.15, 5, -3.1, -60.0, ("manaus",)),
    "AC": (0.08, 6, -9.97, -67.8, ("rio branco",)),
    "AP": (0.07, 6, 0.03, -51.1, ("macapa",)),
    "RR": (0.05, 6, 2.8, -60.7, ("boa vista",)),
}
SELLER_STATES = {"SP": 60, "PR": 8, "MG": 8, "SC": 4, "RJ": 5, "RS": 2, "GO": 1, "DF": 1, "BA": 1, "ES": 1}

# Portuguese category -> (English name, popularity weight, typical price in BRL, typical weight in g)
CATEGORIES: dict[str, tuple[str, float, float, int]] = {
    "cama_mesa_banho": ("bed_bath_table", 10, 90, 1800),
    "beleza_saude": ("health_beauty", 9, 120, 900),
    "esporte_lazer": ("sports_leisure", 8, 110, 1600),
    "moveis_decoracao": ("furniture_decor", 7.5, 85, 2600),
    "informatica_acessorios": ("computers_accessories", 7, 115, 900),
    "utilidades_domesticas": ("housewares", 6, 90, 2300),
    "relogios_presentes": ("watches_gifts", 5.5, 200, 600),
    "telefonia": ("telephony", 4, 70, 300),
    "ferramentas_jardim": ("garden_tools", 4, 110, 2500),
    "automotivo": ("auto", 3.8, 140, 2000),
    "brinquedos": ("toys", 3.7, 115, 1800),
    "cool_stuff": ("cool_stuff", 3.4, 165, 2400),
    "perfumaria": ("perfumery", 3, 120, 500),
    "bebes": ("baby", 2.7, 125, 3000),
    "eletronicos": ("electronics", 2.4, 55, 400),
    "papelaria": ("stationery", 2.2, 90, 1500),
    "fashion_bolsas_e_acessorios": ("fashion_bags_accessories", 1.8, 75, 400),
    "pet_shop": ("pet_shop", 1.6, 110, 2000),
    "eletroportateis": ("small_appliances", 0.6, 280, 3500),
    "pcs": ("computers", 0.2, 1100, 6000),
    "portateis_casa_forno_e_cafe": ("small_appliances_home_oven_and_coffee", 0.07, 620, 4000),
}
UNTRANSLATED_CATEGORY = "pc_gamer"  # like the real data: one category has no English name

STATUS_WEIGHTS = {
    "delivered": 97.0,
    "shipped": 1.1,
    "canceled": 0.6,
    "unavailable": 0.6,
    "invoiced": 0.3,
    "processing": 0.3,
    "created": 0.05,
    "approved": 0.05,
}
COMMENTS_GOOD = ("Produto muito bom, recomendo.", "Chegou antes do prazo.", "Otimo vendedor.")
COMMENTS_BAD = ("Produto nao chegou.", "Entrega atrasada.", "Veio com defeito.")

HEADERS: dict[str, list[str]] = {
    "customers": ["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"],
    "geolocation": [
        "geolocation_zip_code_prefix",
        "geolocation_lat",
        "geolocation_lng",
        "geolocation_city",
        "geolocation_state",
    ],
    "orders": [
        "order_id",
        "customer_id",
        "order_status",
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ],
    "order_items": [
        "order_id",
        "order_item_id",
        "product_id",
        "seller_id",
        "shipping_limit_date",
        "price",
        "freight_value",
    ],
    "order_payments": ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
    "order_reviews": [
        "review_id",
        "order_id",
        "review_score",
        "review_comment_title",
        "review_comment_message",
        "review_creation_date",
        "review_answer_timestamp",
    ],
    "products": [
        "product_id",
        "product_category_name",
        "product_name_lenght",
        "product_description_lenght",
        "product_photos_qty",
        "product_weight_g",
        "product_length_cm",
        "product_height_cm",
        "product_width_cm",
    ],
    "sellers": ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
    "category_translation": ["product_category_name", "product_category_name_english"],
}


def _ts(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S") if moment else ""


def _new_id(rng: random.Random) -> str:
    """32 hex characters, like the ids in the real data."""
    return f"{rng.getrandbits(128):032x}"


def _pick(rng: random.Random, weights: dict) -> str:
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def generate_demo_tables(seed: int = DEMO_SEED, scale: float = DEMO_SCALE) -> dict[str, list[list]]:
    """Invent every Olist table. Returns table name -> rows (header not included)."""
    rng = random.Random(seed)
    tables: dict[str, list[list]] = {name: [] for name in HEADERS}
    zips: dict[str, tuple[str, str]] = {}  # zip prefix -> (city, state), for the geolocation table

    def new_zip(state: str) -> tuple[str, str]:
        city = rng.choice(STATES[state][4])
        prefix = f"{rng.randint(1000, 99999):05d}"
        zips[prefix] = (city, state)
        return prefix, city

    # ----- Sellers -----
    sellers = []
    for _ in range(round(3100 * scale)):
        state = _pick(rng, SELLER_STATES)
        prefix, city = new_zip(state)
        seller = (_new_id(rng), state)
        sellers.append(seller)
        tables["sellers"].append([seller[0], prefix, city, state])
    seller_odds = list(accumulate(rng.paretovariate(1.2) for _ in sellers))  # a few sellers sell a lot

    # ----- Products -----
    category_weights = {name: info[1] for name, info in CATEGORIES.items()}
    category_weights[UNTRANSLATED_CATEGORY] = 0.05
    products = []
    for _ in range(round(32000 * scale)):
        category = _pick(rng, category_weights)
        typical_price, typical_weight = CATEGORIES.get(category, ("", 0, 1200, 5000))[2:]
        weight = max(50, int(typical_weight * rng.lognormvariate(0, 0.8)))
        price = round(max(3.0, typical_price * rng.lognormvariate(-0.2, 0.7)), 2)
        if rng.random() < 0.015:  # a few products have no category, as in the real data
            category_text, name_len, desc_len, photos = "", "", "", ""
        else:
            category_text = category
            name_len, desc_len, photos = rng.randint(20, 60), rng.randint(80, 2500), rng.randint(1, 6)
        side = max(5, round((weight / 8) ** (1 / 3) * 2))
        products.append((_new_id(rng), price, weight))
        tables["products"].append(
            [products[-1][0], category_text, name_len, desc_len, photos, weight, side + rng.randint(0, 20), side, side]
        )
    product_odds = list(accumulate(rng.paretovariate(1.5) for _ in products))

    # ----- Customers, orders, items, payments, reviews -----
    people: list[tuple[str, str]] = []  # (customer_unique_id, state) of earlier buyers
    state_weights = {name: info[0] for name, info in STATES.items()}
    strike_start, strike_end = datetime(2018, 2, 10), datetime(2018, 3, 25)  # a carrier problem: more late orders
    data_end = datetime(2018, 10, 17)

    for month, real_count in MONTHLY_ORDERS.items():
        first_day = datetime.strptime(month + "-01", "%Y-%m-%d")
        next_month = (first_day + timedelta(days=32)).replace(day=1)
        count = max(1, round(real_count * scale))
        for _ in range(count):
            bought = first_day + timedelta(seconds=rng.random() * (next_month - first_day).total_seconds())
            if month == "2017-11" and rng.random() < 0.25:  # Black Friday spike
                bought = datetime(2017, 11, 24, rng.randint(0, 23), rng.randint(0, 59))

            # About 3% of orders come from someone who already bought before.
            if people and rng.random() < 0.03:
                unique_id, state = rng.choice(people)
            else:
                unique_id, state = _new_id(rng), _pick(rng, state_weights)
                people.append((unique_id, state))
            customer_id, order_id = _new_id(rng), _new_id(rng)
            prefix, city = new_zip(state)
            tables["customers"].append([customer_id, unique_id, prefix, city, state])

            # Items: most orders have one item.
            n_items = rng.choices([1, 2, 3, 4], weights=[90, 7, 2, 1])[0]
            product = rng.choices(products, cum_weights=product_odds)[0]
            seller = rng.choices(sellers, cum_weights=seller_odds)[0]
            distance = abs(STATES[state][1] - STATES[seller[1]][1])
            shipping_limit = bought + timedelta(days=rng.randint(3, 7))
            item_rows = []
            total_weight_kg = 0.0
            for line in range(1, n_items + 1):
                if line > 1 and rng.random() < 0.4:  # sometimes a different product in the same order
                    product = rng.choices(products, cum_weights=product_odds)[0]
                total_weight_kg += product[2] / 1000
                freight = round(max(0.0, 8 + product[2] / 1000 * 2.5 + distance * 4 + rng.uniform(-3, 6)), 2)
                item_rows.append([order_id, line, product[0], seller[0], _ts(shipping_limit), product[1], freight])
            goods_value = sum(row[5] + row[6] for row in item_rows)

            # Dates and delivery. Late is more likely for far away, heavy, multi-item orders
            # and during the carrier problem: this is the signal the late-delivery model can learn.
            status = _pick(rng, STATUS_WEIGHTS) if bought < datetime(2018, 8, 20) else "shipped"
            if month in ("2018-09", "2018-10"):
                status = rng.choice(["canceled", "shipped", "invoiced"])
            approved = (
                bought + timedelta(minutes=rng.randint(10, 60 * 48)) if status not in ("created", "canceled") else None
            )
            promised_days = rng.randint(12, 30) + 3 * distance
            estimated = (bought + timedelta(days=promised_days)).replace(hour=0, minute=0, second=0, microsecond=0)
            score = (
                -3.4
                + 0.5 * distance
                - 0.07 * (promised_days - 20)
                + 0.08 * min(total_weight_kg, 30)
                + 1.8 * (strike_start < bought < strike_end)
                + 0.4 * (n_items > 1)
            )
            late = rng.random() < 1 / (1 + math.exp(-score))
            actual_days = promised_days + rng.randint(1, 20) if late else rng.randint(3, max(4, promised_days - 1))
            delivered = bought + timedelta(days=actual_days, hours=rng.randint(0, 23))
            if delivered > data_end and status == "delivered":
                status = "shipped"
            carrier = (
                approved + timedelta(days=rng.randint(1, 5))
                if approved and status in ("delivered", "shipped")
                else None
            )
            tables["orders"].append(
                [
                    order_id,
                    customer_id,
                    status,
                    _ts(bought),
                    _ts(approved),
                    _ts(carrier),
                    _ts(delivered) if status == "delivered" else "",
                    _ts(estimated),
                ]
            )
            if status in ("created", "unavailable") and rng.random() < 0.7:
                continue  # these orders often have no items or payment yet, as in the real data
            tables["order_items"].extend(item_rows)

            # Payments: card in instalments, boleto, or a voucher plus a card.
            payment_type = rng.choices(["credit_card", "boleto", "voucher", "debit_card"], weights=[74, 19, 5.5, 1.5])[
                0
            ]
            total = round(goods_value, 2)
            if payment_type == "voucher" and total > 30 and rng.random() < 0.5:
                voucher = round(rng.uniform(10, min(100, total - 5)), 2)
                tables["order_payments"].append([order_id, 1, "voucher", 1, voucher])
                tables["order_payments"].append(
                    [order_id, 2, "credit_card", rng.randint(1, 6), round(total - voucher, 2)]
                )
            else:
                installments = rng.choices(range(1, 11), weights=[50, 12, 10, 7, 5, 4, 3, 3, 2, 4])[0]
                installments = installments if payment_type == "credit_card" else 1
                tables["order_payments"].append([order_id, 1, payment_type, installments, total])

            # Reviews: most delivered orders get one; late orders get worse scores.
            if status == "delivered" or rng.random() < 0.3:
                weights = [30, 10, 15, 20, 25] if late else [6, 2, 7, 20, 65]
                stars = rng.choices([1, 2, 3, 4, 5], weights=weights)[0]
                sent = (delivered if status == "delivered" else estimated) + timedelta(days=1)
                sent = sent.replace(hour=0, minute=0, second=0, microsecond=0)
                comment = ""
                if rng.random() < 0.4:
                    comment = rng.choice(COMMENTS_GOOD if stars >= 4 else COMMENTS_BAD)
                answered = sent + timedelta(days=rng.randint(0, 5), hours=rng.randint(1, 23))
                tables["order_reviews"].append([_new_id(rng), order_id, stars, "", comment, _ts(sent), _ts(answered)])

    # ----- Geolocation (a few points per zip prefix) and category names -----
    for prefix, (city, state) in zips.items():
        lat, lng = STATES[state][2], STATES[state][3]
        for _ in range(rng.randint(1, 3)):
            tables["geolocation"].append(
                [prefix, round(lat + rng.uniform(-0.5, 0.5), 6), round(lng + rng.uniform(-0.5, 0.5), 6), city, state]
            )
    tables["category_translation"] = [[name, info[0]] for name, info in CATEGORIES.items()]
    return tables


def write_demo_csvs(folder: Path, seed: int = DEMO_SEED, scale: float = DEMO_SCALE) -> Path:
    """Write the demo tables as CSV files with the original Kaggle file names."""
    folder.mkdir(parents=True, exist_ok=True)
    for table, rows in generate_demo_tables(seed, scale).items():
        with open(folder / OLIST_FILES[table], "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADERS[table])
            writer.writerows(rows)
    return folder


def build_demo_database(
    db_path: Path = DEMO_DB_PATH, seed: int = DEMO_SEED, scale: float = DEMO_SCALE
) -> dict[str, int]:
    """Build a demo DuckDB file at db_path. Returns rows per table.

    It is built under a temporary name and renamed at the end, so the app never
    sees a half-built database.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_db = db_path.with_name(db_path.stem + "_demo_building.duckdb")
    with tempfile.TemporaryDirectory() as folder:
        counts = build_olist_database(write_demo_csvs(Path(folder), seed, scale), temp_db)
    with duckdb.connect(str(temp_db)) as con:
        con.execute(f"CREATE TABLE {MARKER_TABLE} (note VARCHAR, seed INTEGER, built_at TIMESTAMP)")
        con.execute(
            f"INSERT INTO {MARKER_TABLE} VALUES (?, ?, ?)",
            ["Synthetic demo data in the shape of Olist. Not real business numbers.", seed, datetime.now()],
        )
    temp_db.replace(db_path)
    return counts


def is_demo_database(db_path: Path = config.ANALYTICS_DB_PATH) -> bool:
    """True if the database at db_path was made by this module (it has the marker table)."""
    if not db_path.is_file():
        return False
    with open_readonly_connection(db_path) as con:  # same settings as every other reader
        found = con.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", [MARKER_TABLE]
        ).fetchall()[0][0]
    return found > 0


def ensure_analytics_database(db_path: Path = config.ANALYTICS_DB_PATH, scale: float = DEMO_SCALE) -> bool:
    """Make sure the app has a database to read. Returns True if it is DEMO data.

    A real database is never replaced: the demo is built only when none exists
    (for example on a fresh online deployment).
    """
    if not db_path.is_file():
        build_demo_database(db_path, scale=scale)
    return is_demo_database(db_path)


if __name__ == "__main__":
    rows = build_demo_database()
    print(f"Built {DEMO_DB_PATH.name} (synthetic demo data, seed {DEMO_SEED}):")
    for name, count in rows.items():
        print(f"  {name:<22}{count:>10,}")
