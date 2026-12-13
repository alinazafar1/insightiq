"""Semantic layer: what each table and column MEANS, and which ones may be queried.

The database knows types; it does not know that `customer_id` is one id per
ORDER (not per person) or that joining items and payments multiplies rows.
This module writes that knowledge down once, so that:
- the SQL validator can allow ONLY the tables and columns listed here, and
- the NL->SQL engine (and later an LLM) gets correct business meaning.

Run a consistency check against the built database:
    python -m src.analytics.semantic_layer
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb

import config


@dataclass(frozen=True)
class TableInfo:
    name: str
    description: str
    grain: str  # what ONE row represents
    columns: dict[str, str]  # column -> meaning (only these are queryable)
    primary_key: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Relationship:
    """`many_table.many_column` points to `one_table.one_column` (many-to-one)."""

    many_table: str
    many_column: str
    one_table: str
    one_column: str


@dataclass(frozen=True)
class SemanticModel:
    tables: dict[str, TableInfo]
    relationships: tuple[Relationship, ...] = field(default_factory=tuple)

    def allowed_columns(self) -> dict[str, frozenset[str]]:
        return {name: frozenset(t.columns) for name, t in self.tables.items()}

    def relationship_between(self, table_a: str, table_b: str) -> Relationship | None:
        for rel in self.relationships:
            if {rel.many_table, rel.one_table} == {table_a, table_b}:
                return rel
        return None

    def describe(self) -> str:
        """Plain-text summary of the model (for the UI and, later, LLM prompts)."""
        lines = []
        for t in self.tables.values():
            lines.append(f"TABLE {t.name}: {t.description} One row = {t.grain}.")
            for col, meaning in t.columns.items():
                lines.append(f"  - {col}: {meaning}")
            for note in t.notes:
                lines.append(f"  ! {note}")
        lines.append("JOINS (many -> one):")
        for r in self.relationships:
            lines.append(f"  {r.many_table}.{r.many_column} -> {r.one_table}.{r.one_column}")
        return "\n".join(lines)


OLIST_MODEL = SemanticModel(
    tables={
        "orders": TableInfo(
            name="orders",
            description="Every order placed on the marketplace.",
            grain="one order",
            primary_key=("order_id",),
            columns={
                "order_id": "Unique order identifier.",
                "customer_id": "Customer key FOR THIS ORDER (a new id per order; use customers.customer_unique_id for real people).",
                "order_status": "delivered, shipped, canceled, unavailable, invoiced, processing, created, approved.",
                "order_purchase_timestamp": "When the customer placed the order.",
                "order_approved_at": "When payment was approved (blank if never approved).",
                "order_delivered_carrier_date": "When handed to the carrier (blank if not yet).",
                "order_delivered_customer_date": "When the customer received it (blank if not delivered).",
                "order_estimated_delivery_date": "Delivery date promised at purchase.",
            },
            notes=("Blank delivery dates are expected for orders not yet delivered.",),
        ),
        "customers": TableInfo(
            name="customers",
            description="Customer and location for each order.",
            grain="one order's customer record (customer_id)",
            primary_key=("customer_id",),
            columns={
                "customer_id": "Key linking to orders.customer_id (one per order).",
                "customer_unique_id": "The real person. Count DISTINCT of this for number of customers.",
                "customer_zip_code_prefix": "First 5 digits of the zip code (text code).",
                "customer_city": "City name (lower case).",
                "customer_state": "Two-letter Brazilian state code, e.g. SP, RJ.",
            },
        ),
        "order_items": TableInfo(
            name="order_items",
            description="Products inside each order.",
            grain="one item line within an order",
            primary_key=("order_id", "order_item_id"),
            columns={
                "order_id": "Order this item belongs to.",
                "order_item_id": "Item number within the order (1, 2, 3...).",
                "product_id": "Product sold.",
                "seller_id": "Seller who sold it.",
                "shipping_limit_date": "Deadline for the seller to hand over to the carrier.",
                "price": "Item price in BRL (excluding freight).",
                "freight_value": "Freight charged for this item in BRL (0 = free shipping).",
            },
            notes=("Product revenue = SUM(price) at this grain.",),
        ),
        "order_payments": TableInfo(
            name="order_payments",
            description="How each order was paid.",
            grain="one payment of an order (an order can be paid in several parts)",
            primary_key=("order_id", "payment_sequential"),
            columns={
                "order_id": "Order being paid.",
                "payment_sequential": "Payment number within the order.",
                "payment_type": "credit_card, boleto, voucher, debit_card, not_defined.",
                "payment_installments": "Number of instalments chosen.",
                "payment_value": "Amount paid in BRL (includes freight).",
            },
            notes=(
                "Never join with order_items directly: both have many rows per order, so totals get multiplied (fan-out).",
            ),
        ),
        "order_reviews": TableInfo(
            name="order_reviews",
            description="Customer satisfaction reviews.",
            grain="one review of one order",
            columns={
                "review_id": "Review identifier (NOT unique: a few reviews cover several orders).",
                "order_id": "Order being reviewed.",
                "review_score": "Rating from 1 (worst) to 5 (best).",
                "review_creation_date": "When the review survey was sent.",
                "review_answer_timestamp": "When the customer answered.",
            },
            notes=("Free-text comments are excluded on purpose: they are untrusted customer text.",),
        ),
        "products": TableInfo(
            name="products",
            description="Product catalogue.",
            grain="one product",
            primary_key=("product_id",),
            columns={
                "product_id": "Unique product identifier.",
                "product_category_name": "Category in Portuguese (join category_translation for English).",
                "product_photos_qty": "Number of photos in the listing.",
                "product_weight_g": "Weight in grams.",
                "product_length_cm": "Length in cm.",
                "product_height_cm": "Height in cm.",
                "product_width_cm": "Width in cm.",
            },
        ),
        "sellers": TableInfo(
            name="sellers",
            description="Sellers on the marketplace.",
            grain="one seller",
            primary_key=("seller_id",),
            columns={
                "seller_id": "Unique seller identifier.",
                "seller_zip_code_prefix": "First 5 digits of the seller's zip code (text code).",
                "seller_city": "Seller city (lower case).",
                "seller_state": "Two-letter state code.",
            },
        ),
        "category_translation": TableInfo(
            name="category_translation",
            description="Portuguese to English category names.",
            grain="one category",
            primary_key=("product_category_name",),
            columns={
                "product_category_name": "Category in Portuguese.",
                "product_category_name_english": "Category in English.",
            },
        ),
    },
    relationships=(
        Relationship("orders", "customer_id", "customers", "customer_id"),
        Relationship("order_items", "order_id", "orders", "order_id"),
        Relationship("order_payments", "order_id", "orders", "order_id"),
        Relationship("order_reviews", "order_id", "orders", "order_id"),
        Relationship("order_items", "product_id", "products", "product_id"),
        Relationship("order_items", "seller_id", "sellers", "seller_id"),
        Relationship("products", "product_category_name", "category_translation", "product_category_name"),
    ),
)


def check_model_against_database(model: SemanticModel, con: duckdb.DuckDBPyConnection) -> list[str]:
    """Return problems: listed tables/columns that do not exist in the database."""
    rows = con.execute("SELECT table_name, column_name FROM information_schema.columns").fetchall()
    actual: dict[str, set[str]] = {}
    for table, column in rows:
        actual.setdefault(table, set()).add(column)

    problems = []
    for name, info in model.tables.items():
        if name not in actual:
            problems.append(f"Table '{name}' is not in the database.")
            continue
        for column in info.columns:
            if column not in actual[name]:
                problems.append(f"Column '{name}.{column}' is not in the database.")
    for rel in model.relationships:
        for table, column in ((rel.many_table, rel.many_column), (rel.one_table, rel.one_column)):
            if column not in model.tables.get(table, TableInfo(table, "", "", {})).columns:
                problems.append(f"Join column '{table}.{column}' is not an allowed column.")
    return problems


if __name__ == "__main__":
    with duckdb.connect(str(config.ANALYTICS_DB_PATH), read_only=True) as connection:
        found = check_model_against_database(OLIST_MODEL, connection)
    allowed = OLIST_MODEL.allowed_columns()
    print(f"Tables allowed: {len(allowed)} | columns allowed: {sum(len(c) for c in allowed.values())}")
    print("Problems:", found or "none")
