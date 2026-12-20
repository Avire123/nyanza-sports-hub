"""Shared database and store operations for Nyanza Sports Hub."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
from typing import Iterator
import pandas as pd

DB_PATH = Path("db/nyanza_sports.db")
BACKUP_DIR = Path("data/backups")


@contextmanager
def get_conn(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with foreign keys enabled and close it on exit."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def get_open_session(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Return the most recent OPEN cash session, or None."""
    return conn.execute(
        "SELECT * FROM cash_sessions WHERE status = 'OPEN' ORDER BY session_id DESC LIMIT 1"
    ).fetchone()


def open_cash_session(conn: sqlite3.Connection, cashier: str, opening_float: float) -> int:
    """Open a new cash session and return its session_id."""
    now = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO cash_sessions (cashier, opened_at, opening_float, status) VALUES (?, ?, ?, 'OPEN')",
        (cashier.strip() or "Main Counter", now, float(opening_float)),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_expected_cash(conn: sqlite3.Connection, session_id: int, opening_float: float) -> float:
    """Compute opening float plus cash sales for a session."""
    cash_sales = conn.execute(
        """
        SELECT COALESCE(SUM(p.amount), 0) AS cash_total
        FROM payments p
        JOIN sales s ON p.sale_id = s.sale_id
        WHERE s.session_id = ? AND p.method = 'CASH'
        """,
        (session_id,),
    ).fetchone()["cash_total"]
    return float(opening_float) + float(cash_sales)


def close_cash_session(conn: sqlite3.Connection, session_id: int, actual_cash: float) -> tuple[float, float]:
    """Close an open cash session and return (expected_cash, variance)."""
    row = conn.execute(
        "SELECT opening_float FROM cash_sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Cash session {session_id} not found.")
    expected_cash = get_expected_cash(conn, session_id, float(row["opening_float"]))
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE cash_sessions SET closed_at = ?, expected_cash = ?, actual_cash = ?, status = 'CLOSED' WHERE session_id = ?",
        (now, expected_cash, float(actual_cash), session_id),
    )
    conn.commit()
    return expected_cash, float(actual_cash) - expected_cash


def load_stock(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load current stock joined with barcode and safety_stock."""
    df = pd.read_sql_query(
        """
        SELECT cs.*, v.barcode, v.safety_stock
        FROM current_stock cs
        JOIN variants v ON cs.sku = v.sku
        ORDER BY cs.sku
        """,
        conn,
    )
    if not df.empty:
        df["gross_margin_pct"] = (
            (df["unit_price"] - df["unit_cost"]) / df["unit_price"].replace(0, pd.NA)
        ) * 100
        df["needs_reorder"] = df["on_hand_qty"] <= df["reorder_point"]
    return df


def find_sku_by_query(stock_df: pd.DataFrame, query: str) -> str | None:
    """Match an exact barcode or SKU (case-insensitive) from stock_df."""
    q = query.strip()
    if not q or stock_df.empty:
        return None
    if "barcode" in stock_df.columns:
        barcode_match = stock_df[
            stock_df["barcode"].fillna("").astype(str).str.strip().str.lower() == q.lower()
        ]
        if not barcode_match.empty:
            return str(barcode_match.iloc[0]["sku"])
    sku_match = stock_df[stock_df["sku"].astype(str).str.strip().str.lower() == q.lower()]
    if not sku_match.empty:
        return str(sku_match.iloc[0]["sku"])
    return None


def record_cart_sale(
    conn: sqlite3.Connection,
    session_id: int,
    cart_items: list[dict],
    discount: float,
    pay_method: str,
    mpesa_ref: str | None = None,
) -> dict:
    """Record a multi-item sale, payment, and stock movements atomically."""
    if not cart_items:
        raise ValueError("Cart is empty. Add at least one item before checking out.")
    if pay_method == "MPESA" and not (mpesa_ref and mpesa_ref.strip()):
        raise ValueError("Enter the M-Pesa confirmation code before completing an M-Pesa sale.")

    stock_df = load_stock(conn).set_index("sku")
    validated_items: list[dict] = []
    total_amount = 0.0

    for item in cart_items:
        sku = item["sku"]
        qty = int(item["qty"])
        if qty <= 0:
            raise ValueError(f"Quantity for {sku} must be at least 1.")
        if sku not in stock_df.index:
            raise ValueError(f"SKU {sku} not found.")
        row = stock_df.loc[sku]
        on_hand = int(row["on_hand_qty"])
        if qty > on_hand:
            raise ValueError(f"Insufficient stock for {sku}. On hand: {on_hand}, requested: {qty}.")
        unit_price = float(row["unit_price"])
        unit_cost = float(row["unit_cost"])
        line_total = qty * unit_price
        total_amount += line_total
        validated_items.append(
            {
                "sku": sku,
                "name": f"{row['brand']} {row['item_name']} ({row['size']}, {row['color']})",
                "qty": qty,
                "unit_price": unit_price,
                "unit_cost": unit_cost,
                "line_total": line_total,
            }
        )

    net_amount = max(total_amount - float(discount), 0.0)
    now = datetime.now().isoformat(timespec="seconds")
    ref_val = mpesa_ref.strip().upper() if pay_method == "MPESA" and mpesa_ref else None

    cur = conn.cursor()
    cur.execute(
        "INSERT INTO sales (session_id, sold_at, total_amount, discount_amount, net_amount) VALUES (?, ?, ?, ?, ?)",
        (session_id, now, total_amount, float(discount), net_amount),
    )
    sale_id = int(cur.lastrowid)

    for item in validated_items:
        cur.execute(
            "INSERT INTO sale_items (sale_id, sku, qty, unit_price, unit_cost) VALUES (?, ?, ?, ?, ?)",
            (sale_id, item["sku"], item["qty"], item["unit_price"], item["unit_cost"]),
        )
        cur.execute(
            "INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes) VALUES (?, 'SALE', ?, ?, ?, ?)",
            (item["sku"], -item["qty"], f"SALE-{sale_id}", now, f"{pay_method} checkout"),
        )

    cur.execute(
        "INSERT INTO payments (sale_id, method, amount, mpesa_ref) VALUES (?, ?, ?, ?)",
        (sale_id, pay_method, net_amount, ref_val),
    )
    conn.commit()

    return {
        "sale_id": sale_id,
        "sold_at": now,
        "items": validated_items,
        "total_amount": total_amount,
        "discount_amount": float(discount),
        "net_amount": net_amount,
        "pay_method": pay_method,
        "mpesa_ref": ref_val,
    }


def log_stock_movement(
    conn: sqlite3.Connection,
    sku: str,
    movement_type: str,
    qty_delta: int,
    reference_id: str,
    notes: str,
) -> None:
    """Log a GRN, RETURN, or ADJUSTMENT movement with non-negative stock guard."""
    if qty_delta == 0:
        raise ValueError("Quantity change cannot be 0.")
    row = conn.execute(
        "SELECT on_hand_qty FROM current_stock WHERE sku = ?",
        (sku,),
    ).fetchone()
    if row is None:
        raise ValueError(f"SKU {sku} not found.")
    new_qty = int(row["on_hand_qty"]) + int(qty_delta)
    if new_qty < 0:
        raise ValueError(
            f"Adjustment would make stock negative for {sku} (on hand: {row['on_hand_qty']}, delta: {qty_delta})."
        )
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (sku, movement_type, int(qty_delta), reference_id, now, notes),
    )
    conn.commit()


def create_product_and_variant(
    conn: sqlite3.Connection,
    brand: str,
    category: str,
    item_name: str,
    unit_cost: float,
    unit_price: float,
    sku: str,
    size: str,
    color: str,
    barcode: str | None = None,
    reorder_point: int = 5,
    safety_stock: int = 2,
    initial_qty: int = 0,
) -> str:
    """Create (or reuse) a product and add a new variant + optional opening stock."""
    clean_sku = sku.strip().upper()
    clean_brand = brand.strip()
    clean_cat = category.strip()
    clean_name = item_name.strip()
    clean_size = size.strip()
    clean_color = color.strip()
    clean_barcode = barcode.strip() if barcode and barcode.strip() else None

    if not all([clean_sku, clean_brand, clean_cat, clean_name, clean_size, clean_color]):
        raise ValueError("Brand, category, item name, SKU, size, and color are required.")
    if unit_cost < 0 or unit_price <= 0:
        raise ValueError("Unit price must be greater than 0 and unit cost cannot be negative.")

    cur = conn.cursor()
    prod = cur.execute(
        "SELECT product_id FROM products WHERE brand = ? AND category = ? AND item_name = ?",
        (clean_brand, clean_cat, clean_name),
    ).fetchone()
    if prod is None:
        cur.execute(
            "INSERT INTO products (brand, category, item_name, unit_cost, unit_price, active) VALUES (?, ?, ?, ?, ?, 1)",
            (clean_brand, clean_cat, clean_name, float(unit_cost), float(unit_price)),
        )
        product_id = int(cur.lastrowid)
    else:
        product_id = int(prod["product_id"])

    cur.execute(
        """
        INSERT INTO variants (sku, product_id, size, color, barcode, reorder_point, safety_stock)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (clean_sku, product_id, clean_size, clean_color, clean_barcode, int(reorder_point), int(safety_stock)),
    )

    if initial_qty > 0:
        now = datetime.now().isoformat(timespec="seconds")
        cur.execute(
            """
            INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes)
            VALUES (?, 'OPENING', ?, ?, ?, 'Catalog opening stock')
            """,
            (clean_sku, int(initial_qty), f"OPEN-{clean_sku}", now),
        )

    conn.commit()
    return clean_sku


def backup_database(db_path: Path = DB_PATH, backup_dir: Path = BACKUP_DIR) -> Path:
    """Create a consistent SQLite hot backup in backup_dir."""
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found at {db_path}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"nyanza_sports_{stamp}.db"
    with closing(sqlite3.connect(db_path)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
    return dest
