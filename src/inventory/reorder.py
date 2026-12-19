from datetime import datetime
from pathlib import Path
import sqlite3
import pandas as pd

DB_PATH = Path("db/nyanza_sports.db")
EXPORT_PATH = Path("data/processed/restock_queue.csv")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def log_grn(sku: str, qty_received: int, reference_id: str, notes: str = "") -> None:
    """Append a Goods Received Note (GRN) to stock_movements."""
    if qty_received <= 0:
        raise ValueError("qty_received must be greater than 0")
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes)
            VALUES (?, 'GRN', ?, ?, ?, ?)
            """,
            (sku, qty_received, reference_id, now, notes or "Supplier delivery"),
        )
        conn.commit()
    print(f"Logged GRN: +{qty_received} units for {sku} (Ref: {reference_id})")


def generate_restock_queue() -> pd.DataFrame:
    """Find SKUs at or below reorder_point and export a supplier restock sheet."""
    with get_conn() as conn:
        df = pd.read_sql_query(
            """
            SELECT
                cs.sku,
                cs.brand,
                cs.category,
                cs.item_name,
                cs.size,
                cs.color,
                cs.on_hand_qty,
                v.reorder_point,
                v.safety_stock,
                cs.unit_cost
            FROM current_stock cs
            JOIN variants v ON cs.sku = v.sku
            WHERE cs.on_hand_qty <= v.reorder_point
            ORDER BY cs.on_hand_qty ASC
            """,
            conn,
        )

    if df.empty:
        print("All SKUs are above their reorder point. No restock needed today.")
        return df

    # Suggest enough units to get back to (reorder_point * 2) + safety_stock
    df["suggested_order_qty"] = ((df["reorder_point"] * 2) + df["safety_stock"]) - df["on_hand_qty"]
    df["est_po_cost_kes"] = df["suggested_order_qty"] * df["unit_cost"]

    EXPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(EXPORT_PATH, index=False)
    print(f"Exported {len(df)} low-stock SKU(s) to {EXPORT_PATH}")
    print(df[["sku", "on_hand_qty", "reorder_point", "suggested_order_qty", "est_po_cost_kes"]].to_string(index=False))
    return df


if __name__ == "__main__":
    generate_restock_queue()
