from datetime import datetime
from pathlib import Path
import sqlite3
import pandas as pd

DB_PATH = Path("db/nyanza_sports.db")
EXPORT_DIR = Path("data/processed/daily")


def run_daily_close() -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    out_dir = EXPORT_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DB_PATH) as conn:
        sales_df = pd.read_sql_query(
            """
            SELECT s.sale_id, s.session_id, s.sold_at, s.total_amount, s.discount_amount, s.net_amount,
                   p.method, p.amount AS paid_amount, p.mpesa_ref
            FROM sales s
            LEFT JOIN payments p ON s.sale_id = p.sale_id
            ORDER BY s.sale_id
            """,
            conn,
        )
        stock_df = pd.read_sql_query("SELECT * FROM current_stock ORDER BY sku", conn)
        sessions_df = pd.read_sql_query("SELECT * FROM cash_sessions ORDER BY session_id DESC", conn)

    # Export snapshots
    sales_path = out_dir / f"sales_{today}.csv"
    stock_path = out_dir / f"stock_{today}.csv"
    sessions_path = out_dir / f"sessions_{today}.csv"

    sales_df.to_csv(sales_path, index=False)
    stock_df.to_csv(stock_path, index=False)
    sessions_df.to_csv(sessions_path, index=False)

    print(f"=== Nyanza Sports Hub — Daily Close ({today}) ===")
    print(f"Snapshots saved to: {out_dir}")

    if sales_df.empty:
        print("No sales recorded yet.")
    else:
        print("\nPayment Rail Summary:")
        summary = sales_df.groupby("method", dropna=False)["paid_amount"].agg(["count", "sum"])
        print(summary.to_string())

        # Audit 1: MPESA payments missing a reference code
        missing_ref = sales_df[
            (sales_df["method"] == "MPESA")
            & (sales_df["mpesa_ref"].isna() | (sales_df["mpesa_ref"].astype(str).str.strip() == ""))
        ]
        if not missing_ref.empty:
            print(f"\n[ALERT] {len(missing_ref)} MPESA payment(s) missing reference code!")
        else:
            print("\n[OK] All MPESA payments have reference codes.")

    # Audit 2: Still-open cash sessions
    open_sessions = sessions_df[sessions_df["status"] == "OPEN"] if not sessions_df.empty else pd.DataFrame()
    if not open_sessions.empty:
        print(f"[ALERT] {len(open_sessions)} cash session(s) are still OPEN.")
    else:
        print("[OK] All cash sessions are closed.")

    missing_ref_count = 0
    if not sales_df.empty:
        missing_ref_count = int(
            len(
                sales_df[
                    (sales_df["method"] == "MPESA")
                    & (sales_df["mpesa_ref"].isna() | (sales_df["mpesa_ref"].astype(str).str.strip() == ""))
                ]
            )
        )

    return {
        "date": today,
        "out_dir": str(out_dir),
        "sales_count": int(len(sales_df)),
        "missing_mpesa_refs": missing_ref_count,
        "open_sessions": int(len(open_sessions)),
    }


if __name__ == "__main__":
    run_daily_close()
