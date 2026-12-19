from datetime import datetime
from pathlib import Path
import sqlite3
import pandas as pd
import streamlit as st

DB_PATH = Path("db/nyanza_sports.db")

st.set_page_config(page_title="Nyanza Sports Hub — POS & Pulse", layout="wide")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_open_session(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT * FROM cash_sessions WHERE status = 'OPEN' ORDER BY session_id DESC LIMIT 1"
    ).fetchone()


def load_stock(conn: sqlite3.Connection) -> pd.DataFrame:
    df = pd.read_sql_query("SELECT * FROM current_stock ORDER BY sku", conn)
    if not df.empty:
        df["gross_margin_pct"] = (
            (df["unit_price"] - df["unit_cost"]) / df["unit_price"].replace(0, pd.NA)
        ) * 100
        df["needs_reorder"] = df["on_hand_qty"] <= df["reorder_point"]
    return df


st.title("Nyanza Sports Hub")
st.caption("Local-first POS Checkout Desk & Owner Store Pulse")

if not DB_PATH.exists():
    st.error("Database not found at db/nyanza_sports.db. Run init_db.py and seed_data.py first.")
    st.stop()

tab_pos, tab_pulse = st.tabs(["Checkout Desk", "Store Pulse"])

with tab_pos:
    with get_conn() as conn:
        session = get_open_session(conn)
        stock_df = load_stock(conn)

    col_sess, _ = st.columns([2, 1])
    with col_sess:
        if session is None:
            st.warning("No cash session is currently OPEN.")
            with st.form("open_session_form"):
                cashier = st.text_input("Cashier Name", value="Main Counter")
                opening_float = st.number_input("Opening Cash Float (KES)", min_value=0.0, value=2000.0, step=100.0)
                if st.form_submit_button("Open Shift"):
                    now = datetime.now().isoformat(timespec="seconds")
                    with get_conn() as conn:
                        conn.execute(
                            "INSERT INTO cash_sessions (cashier, opened_at, opening_float, status) VALUES (?, ?, ?, 'OPEN')",
                            (cashier.strip() or "Main Counter", now, opening_float),
                        )
                        conn.commit()
                    st.rerun()
        else:
            st.success(
                f"Shift #{session['session_id']} OPEN — Cashier: {session['cashier']} | Float: KES {session['opening_float']:,.0f}"
            )

    if session is not None and not stock_df.empty:
        st.divider()
        sku_options = stock_df["sku"].tolist()
        sku_labels = {
            row["sku"]: (
                f"{row['sku']} — {row['brand']} {row['item_name']} "
                f"({row['size']}, {row['color']}) | Stock: {row['on_hand_qty']} | KES {row['unit_price']:,.0f}"
            )
            for _, row in stock_df.iterrows()
        }

        with st.form("checkout_form"):
            selected_sku = st.selectbox("Item / Variant", options=sku_options, format_func=lambda s: sku_labels[s])
            qty = st.number_input("Quantity", min_value=1, value=1, step=1)
            discount = st.number_input("Discount (KES)", min_value=0.0, value=0.0, step=50.0)

            c1, c2, c3 = st.columns(3)
            with c1:
                pay_method = st.selectbox("Payment Method", ["MPESA", "CASH", "CARD"])
            with c2:
                mpesa_ref = st.text_input("M-Pesa Ref (required for MPESA)", placeholder="e.g. TJ94K8L2P1")
            with c3:
                submitted = st.form_submit_button("Record Sale", type="primary")

            if submitted:
                row = stock_df.loc[stock_df["sku"] == selected_sku].iloc[0]
                on_hand = int(row["on_hand_qty"])
                unit_price = float(row["unit_price"])
                unit_cost = float(row["unit_cost"])

                if qty > on_hand:
                    st.error(f"Insufficient stock for {selected_sku}. On hand: {on_hand}")
                elif pay_method == "MPESA" and not mpesa_ref.strip():
                    st.error("Enter the M-Pesa confirmation code before completing an M-Pesa sale.")
                else:
                    total_amount = qty * unit_price
                    net_amount = max(total_amount - discount, 0.0)
                    now = datetime.now().isoformat(timespec="seconds")
                    ref_val = mpesa_ref.strip().upper() if pay_method == "MPESA" else None

                    try:
                        with get_conn() as conn:
                            cur = conn.cursor()
                            cur.execute(
                                "INSERT INTO sales (session_id, sold_at, total_amount, discount_amount, net_amount) VALUES (?, ?, ?, ?, ?)",
                                (session["session_id"], now, total_amount, discount, net_amount),
                            )
                            sale_id = cur.lastrowid
                            cur.execute(
                                "INSERT INTO sale_items (sale_id, sku, qty, unit_price, unit_cost) VALUES (?, ?, ?, ?, ?)",
                                (sale_id, selected_sku, int(qty), unit_price, unit_cost),
                            )
                            cur.execute(
                                "INSERT INTO payments (sale_id, method, amount, mpesa_ref) VALUES (?, ?, ?, ?)",
                                (sale_id, pay_method, net_amount, ref_val),
                            )
                            cur.execute(
                                "INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes) VALUES (?, 'SALE', ?, ?, ?, ?)",
                                (selected_sku, -int(qty), f"SALE-{sale_id}", now, f"{pay_method} checkout"),
                            )
                            conn.commit()
                        st.success(f"Sale #{sale_id} recorded — KES {net_amount:,.0f} ({pay_method})")
                        st.rerun()
                    except sqlite3.IntegrityError as exc:
                        st.error(f"Transaction rejected (possible duplicate M-Pesa ref): {exc}")

        st.divider()
        with st.expander("Close Current Shift & Reconcile Cash"):
            with get_conn() as conn:
                cash_sales = conn.execute(
                    """
                    SELECT COALESCE(SUM(p.amount), 0) AS cash_total
                    FROM payments p
                    JOIN sales s ON p.sale_id = s.sale_id
                    WHERE s.session_id = ? AND p.method = 'CASH'
                    """,
                    (session["session_id"],),
                ).fetchone()["cash_total"]

            expected_cash = float(session["opening_float"]) + float(cash_sales)
            st.write(
                f"Opening Float: KES {session['opening_float']:,.0f} + Cash Sales: KES {cash_sales:,.0f} = "
                f"**Expected Cash: KES {expected_cash:,.0f}**"
            )
            actual_cash = st.number_input("Counted Cash in Drawer (KES)", min_value=0.0, value=expected_cash, step=50.0)
            if st.button("Close Shift"):
                now = datetime.now().isoformat(timespec="seconds")
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE cash_sessions SET closed_at = ?, expected_cash = ?, actual_cash = ?, status = 'CLOSED' WHERE session_id = ?",
                        (now, expected_cash, actual_cash, session["session_id"]),
                    )
                    conn.commit()
                st.success(f"Shift #{session['session_id']} closed. Variance: KES {actual_cash - expected_cash:+,.0f}")
                st.rerun()

with tab_pulse:
    with get_conn() as conn:
        stock_df = load_stock(conn)
        payments_df = pd.read_sql_query(
            """
            SELECT p.method, SUM(p.amount) AS total_kes, COUNT(*) AS tx_count
            FROM payments p
            GROUP BY p.method
            """,
            conn,
        )
        items_df = pd.read_sql_query(
            """
            SELECT
                SUM(si.qty * si.unit_price) AS gross_rev,
                SUM(si.qty * (si.unit_price - si.unit_cost)) AS gross_profit
            FROM sale_items si
            """,
            conn,
        )
        recent_sales_df = pd.read_sql_query(
            """
            SELECT s.sale_id, s.sold_at, s.net_amount, p.method, p.mpesa_ref
            FROM sales s
            LEFT JOIN payments p ON s.sale_id = p.sale_id
            ORDER BY s.sale_id DESC
            LIMIT 20
            """,
            conn,
        )

    gross_rev = float(items_df["gross_rev"].iloc[0] or 0.0)
    gross_profit = float(items_df["gross_profit"].iloc[0] or 0.0)
    reorder_count = int(stock_df["needs_reorder"].sum()) if not stock_df.empty else 0

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Gross Revenue", f"KES {gross_rev:,.0f}")
    m2.metric("Gross Profit", f"KES {gross_profit:,.0f}")
    m3.metric("SKUs at/Below ROP", str(reorder_count))
    m4.metric("Active Variants", str(len(stock_df)))

    st.subheader("Payment Rail Breakdown")
    if payments_df.empty:
        st.info("No sales recorded yet.")
    else:
        st.dataframe(payments_df, use_container_width=True)

    st.subheader("Current Stock & Reorder Status")
    st.dataframe(stock_df, use_container_width=True)

    st.subheader("Recent Sales")
    st.dataframe(recent_sales_df, use_container_width=True)
