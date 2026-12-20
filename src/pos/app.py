from datetime import datetime
from pathlib import Path
import sqlite3
import sys

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.etl.daily_close import run_daily_close
from src.inventory.reorder import generate_restock_queue
from src.pos.services import (
    DB_PATH,
    backup_database,
    close_cash_session,
    create_product_and_variant,
    find_sku_by_query,
    get_conn,
    get_expected_cash,
    get_open_session,
    load_stock,
    log_stock_movement,
    open_cash_session,
    record_cart_sale,
)

st.set_page_config(page_title="Nyanza Sports Hub — POS & Pulse", layout="wide")


def format_receipt_text(receipt: dict) -> str:
    """Format a plain-text receipt suitable for printing or downloading."""
    lines = [
        "NYANZA SPORTS HUB",
        f"Receipt #: {receipt['sale_id']}",
        f"Date: {receipt['sold_at']}",
        f"Payment: {receipt['pay_method']}"
        + (f" ({receipt['mpesa_ref']})" if receipt.get("mpesa_ref") else ""),
        "-" * 42,
    ]
    for item in receipt["items"]:
        lines.append(
            f"{item['sku']} x{item['qty']} @ KES {item['unit_price']:,.0f} = KES {item['line_total']:,.0f}"
        )
    lines.extend(
        [
            "-" * 42,
            f"Subtotal: KES {receipt['total_amount']:,.0f}",
            f"Discount: KES {receipt['discount_amount']:,.0f}",
            f"Net Paid: KES {receipt['net_amount']:,.0f}",
            "Thank you for shopping at Nyanza Sports Hub!",
        ]
    )
    return "\n".join(lines)


st.session_state.setdefault("cart", [])
st.session_state.setdefault("last_receipt", None)

st.title("Nyanza Sports Hub")
st.caption("Local-first POS Checkout Desk, Inventory Control & Store Pulse")

if not DB_PATH.exists():
    st.error("Database not found at db/nyanza_sports.db. Run init_db.py and seed_data.py first.")
    st.stop()

tab_pos, tab_pulse, tab_grn, tab_catalog = st.tabs(
    ["Checkout Desk", "Store Pulse", "Stock & GRN", "Catalog"]
)

with tab_pos:
    with get_conn() as conn:
        session = get_open_session(conn)
        stock_df = load_stock(conn)

    if session is None:
        st.warning("No cash session is currently OPEN.")
        with st.form("open_session_form"):
            cashier = st.text_input("Cashier name", value="Main Counter")
            opening_float = st.number_input(
                "Opening cash float (KES)", min_value=0.0, value=2000.0, step=100.0
            )
            if st.form_submit_button("Open shift", type="primary", icon=":material/point_of_sale:"):
                with get_conn() as conn:
                    open_cash_session(conn, cashier, opening_float)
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

        left_col, right_col = st.columns([1.2, 1])

        with left_col:
            with st.container(border=True):
                st.subheader("Add items to cart")
                with st.form("barcode_add_form", clear_on_submit=True):
                    b_col1, b_col2 = st.columns([3, 1])
                    with b_col1:
                        scan_query = st.text_input(
                            "Scan barcode or enter SKU",
                            placeholder="Scan barcode or type SKU (e.g. FTW-NIK-MER-42-BLK)",
                        )
                    with b_col2:
                        scan_qty = st.number_input("Scan qty", min_value=1, value=1, step=1)
                    if st.form_submit_button("Add scanned item", icon=":material/qr_code_scanner:"):
                        matched_sku = find_sku_by_query(stock_df, scan_query)
                        if matched_sku is None:
                            st.error(f"No SKU or barcode matched '{scan_query}'.")
                        else:
                            row = stock_df.loc[stock_df["sku"] == matched_sku].iloc[0]
                            existing = next((c for c in st.session_state["cart"] if c["sku"] == matched_sku), None)
                            new_qty = (existing["qty"] if existing else 0) + int(scan_qty)
                            if new_qty > int(row["on_hand_qty"]):
                                st.error(f"Insufficient stock for {matched_sku}. On hand: {int(row['on_hand_qty'])}")
                            else:
                                if existing:
                                    existing["qty"] = new_qty
                                else:
                                    st.session_state["cart"].append(
                                        {
                                            "sku": matched_sku,
                                            "label": f"{row['brand']} {row['item_name']} ({row['size']}, {row['color']})",
                                            "qty": int(scan_qty),
                                            "unit_price": float(row["unit_price"]),
                                        }
                                    )
                                st.rerun()

                with st.form("select_add_form"):
                    selected_sku = st.selectbox(
                        "Browse item / variant",
                        options=sku_options,
                        format_func=lambda s: sku_labels[s],
                    )
                    add_qty = st.number_input("Quantity", min_value=1, value=1, step=1)
                    if st.form_submit_button("Add to cart", icon=":material/add_shopping_cart:"):
                        row = stock_df.loc[stock_df["sku"] == selected_sku].iloc[0]
                        existing = next((c for c in st.session_state["cart"] if c["sku"] == selected_sku), None)
                        new_qty = (existing["qty"] if existing else 0) + int(add_qty)
                        if new_qty > int(row["on_hand_qty"]):
                            st.error(f"Insufficient stock for {selected_sku}. On hand: {int(row['on_hand_qty'])}")
                        else:
                            if existing:
                                existing["qty"] = new_qty
                            else:
                                st.session_state["cart"].append(
                                    {
                                        "sku": selected_sku,
                                        "label": f"{row['brand']} {row['item_name']} ({row['size']}, {row['color']})",
                                        "qty": int(add_qty),
                                        "unit_price": float(row["unit_price"]),
                                    }
                                )
                            st.rerun()

        with right_col:
            with st.container(border=True):
                st.subheader("Current cart & payment")
                cart = st.session_state["cart"]
                if not cart:
                    st.info("Cart is empty. Scan a barcode or add an item on the left.")
                else:
                    subtotal = 0.0
                    for idx, item in enumerate(cart):
                        line_total = item["qty"] * item["unit_price"]
                        subtotal += line_total
                        c_info, c_del = st.columns([5, 1], vertical_alignment="center")
                        with c_info:
                            st.write(
                                f"**{item['sku']}** — {item['label']}  \n"
                                f"{item['qty']} × KES {item['unit_price']:,.0f} = **KES {line_total:,.0f}**"
                            )
                        with c_del:
                            if st.button("", icon=":material/delete:", key=f"rm_cart_{item['sku']}_{idx}"):
                                st.session_state["cart"].pop(idx)
                                st.rerun()

                    st.divider()
                    discount = st.number_input("Discount (KES)", min_value=0.0, value=0.0, step=50.0)
                    net_total = max(subtotal - discount, 0.0)
                    st.metric("Net total due", f"KES {net_total:,.0f}")

                    pay_method = st.segmented_control(
                        "Payment method",
                        ["MPESA", "CASH", "CARD"],
                        default="MPESA",
                    ) or "MPESA"
                    mpesa_ref = ""
                    if pay_method == "MPESA":
                        mpesa_ref = st.text_input(
                            "M-Pesa confirmation code",
                            placeholder="e.g. TJ94K8L2P1",
                        )

                    btn_col1, btn_col2 = st.columns(2)
                    with btn_col1:
                        if st.button("Clear cart", width="stretch", icon=":material/remove_shopping_cart:"):
                            st.session_state["cart"] = []
                            st.rerun()
                    with btn_col2:
                        if st.button("Complete sale", type="primary", width="stretch", icon=":material/check_circle:"):
                            try:
                                with get_conn() as conn:
                                    receipt = record_cart_sale(
                                        conn=conn,
                                        session_id=int(session["session_id"]),
                                        cart_items=cart,
                                        discount=discount,
                                        pay_method=pay_method,
                                        mpesa_ref=mpesa_ref,
                                    )
                                st.session_state["cart"] = []
                                st.session_state["last_receipt"] = receipt
                                st.rerun()
                            except (ValueError, sqlite3.IntegrityError) as exc:
                                st.error(f"Checkout failed: {exc}")

        if st.session_state.get("last_receipt"):
            receipt = st.session_state["last_receipt"]
            with st.container(border=True):
                st.success(
                    f"Sale #{receipt['sale_id']} recorded — KES {receipt['net_amount']:,.0f} ({receipt['pay_method']})"
                )
                r_text = format_receipt_text(receipt)
                st.code(r_text, language=None)
                rc1, rc2 = st.columns(2)
                with rc1:
                    st.download_button(
                        "Download receipt (.txt)",
                        data=r_text,
                        file_name=f"receipt_{receipt['sale_id']}.txt",
                        mime="text/plain",
                        icon=":material/receipt_long:",
                    )
                with rc2:
                    if st.button("Dismiss receipt", icon=":material/close:"):
                        st.session_state["last_receipt"] = None
                        st.rerun()

        st.divider()
        with st.expander("Close current shift & reconcile cash"):
            with get_conn() as conn:
                expected_cash = get_expected_cash(
                    conn, int(session["session_id"]), float(session["opening_float"])
                )
            cash_sales = expected_cash - float(session["opening_float"])
            st.write(
                f"Opening Float: KES {session['opening_float']:,.0f} + Cash Sales: KES {cash_sales:,.0f} = "
                f"**Expected Cash: KES {expected_cash:,.0f}**"
            )
            actual_cash = st.number_input(
                "Counted cash in drawer (KES)", min_value=0.0, value=expected_cash, step=50.0
            )
            if st.button("Close shift", icon=":material/lock:"):
                with get_conn() as conn:
                    _, variance = close_cash_session(conn, int(session["session_id"]), actual_cash)
                st.success(
                    f"Shift #{session['session_id']} closed. Variance: KES {variance:+,.0f}"
                )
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
    m1.metric("Gross Revenue", f"KES {gross_rev:,.0f}", border=True)
    m2.metric("Gross Profit", f"KES {gross_profit:,.0f}", border=True)
    m3.metric("SKUs at/Below ROP", str(reorder_count), border=True)
    m4.metric("Active Variants", str(len(stock_df)), border=True)

    st.subheader("Store Operations & Backups")
    op1, op2, op3 = st.columns(3)
    with op1:
        if st.button("Run daily close & M-Pesa audit", width="stretch", icon=":material/fact_check:"):
            audit = run_daily_close()
            if audit["missing_mpesa_refs"] > 0 or audit["open_sessions"] > 0:
                st.warning(
                    f"Daily close exported to {audit['out_dir']} | "
                    f"Missing M-Pesa refs: {audit['missing_mpesa_refs']} | Open sessions: {audit['open_sessions']}"
                )
            else:
                st.success(
                    f"Daily close exported to {audit['out_dir']} — {audit['sales_count']} sales audited, all clear."
                )
    with op2:
        if st.button("Generate restock PO queue", width="stretch", icon=":material/local_shipping:"):
            restock_df = generate_restock_queue()
            if restock_df.empty:
                st.info("All SKUs are above their reorder point.")
            else:
                st.session_state["restock_csv"] = restock_df.to_csv(index=False)
                st.success(f"Generated restock queue for {len(restock_df)} SKU(s).")
        if st.session_state.get("restock_csv"):
            st.download_button(
                "Download restock_queue.csv",
                data=st.session_state["restock_csv"],
                file_name="restock_queue.csv",
                mime="text/csv",
                width="stretch",
                icon=":material/download:",
            )
    with op3:
        if st.button("Backup database now", width="stretch", icon=":material/backup:"):
            backup_path = backup_database()
            st.success(f"Backup saved to {backup_path}")

    st.subheader("Payment Rail Breakdown")
    if payments_df.empty:
        st.info("No sales recorded yet.")
    else:
        st.dataframe(payments_df, alt="Payment totals and transaction counts by payment method")

    st.subheader("Current Stock & Reorder Status")
    st.dataframe(
        stock_df,
        alt="Current on-hand stock, unit prices, gross margin, and reorder status by SKU",
    )

    st.subheader("Recent Sales")
    st.dataframe(
        recent_sales_df,
        alt="Twenty most recent sales with payment method and M-Pesa reference",
    )

with tab_grn:
    with get_conn() as conn:
        grn_stock_df = load_stock(conn)
        movements_df = pd.read_sql_query(
            """
            SELECT movement_id, sku, movement_type, qty_delta, reference_id, created_at, notes
            FROM stock_movements
            WHERE movement_type IN ('GRN', 'RETURN', 'ADJUSTMENT')
            ORDER BY movement_id DESC
            LIMIT 25
            """,
            conn,
        )

    if grn_stock_df.empty:
        st.warning("No product variants found in the database.")
    else:
        grn_sku_options = grn_stock_df["sku"].tolist()
        grn_sku_labels = {
            row["sku"]: (
                f"{row['sku']} — {row['brand']} {row['item_name']} "
                f"({row['size']}, {row['color']}) | On hand: {row['on_hand_qty']}"
            )
            for _, row in grn_stock_df.iterrows()
        }

        grn_col, adj_col = st.columns(2)

        with grn_col:
            with st.container(border=True):
                st.subheader("Log Supplier Delivery (GRN)")
                st.caption("Record incoming stock to update on-hand quantities immediately.")
                with st.form("grn_form", clear_on_submit=True):
                    grn_sku = st.selectbox(
                        "Item / Variant",
                        options=grn_sku_options,
                        format_func=lambda s: grn_sku_labels[s],
                        key="grn_sku",
                    )
                    qty_received = st.number_input("Quantity received", min_value=1, value=1, step=1, key="grn_qty")
                    reference_id = st.text_input(
                        "GRN / Delivery reference",
                        placeholder="Optional — auto-generated if blank",
                        key="grn_ref",
                    )
                    notes = st.text_input(
                        "Supplier / Notes",
                        placeholder="e.g. Nairobi Sports Distributors",
                        key="grn_notes",
                    )
                    if st.form_submit_button("Log stock receipt", type="primary", icon=":material/inventory_2:"):
                        ref_val = reference_id.strip().upper() or f"GRN-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
                        with get_conn() as conn:
                            log_stock_movement(
                                conn, grn_sku, "GRN", int(qty_received), ref_val, notes.strip() or "Supplier delivery"
                            )
                        st.success(f"Logged +{int(qty_received)} units for {grn_sku} (Ref: {ref_val}).")
                        st.rerun()

        with adj_col:
            with st.container(border=True):
                st.subheader("Returns & Stock Adjustments")
                st.caption("Log customer returns (+) or damaged/lost stock write-offs (-).")
                with st.form("adj_form", clear_on_submit=True):
                    adj_sku = st.selectbox(
                        "Item / Variant",
                        options=grn_sku_options,
                        format_func=lambda s: grn_sku_labels[s],
                        key="adj_sku",
                    )
                    adj_type = st.segmented_control(
                        "Movement type",
                        ["RETURN", "ADJUSTMENT"],
                        default="RETURN",
                    ) or "RETURN"
                    adj_delta = st.number_input(
                        "Quantity delta (+ for return/found, - for damage/loss)",
                        value=1,
                        step=1,
                        key="adj_delta",
                    )
                    adj_ref = st.text_input("Reference / Reason", placeholder="e.g. RET-104 or Damaged sole", key="adj_ref")
                    if st.form_submit_button("Record adjustment", icon=":material/tune:"):
                        try:
                            ref_val = adj_ref.strip() or f"{adj_type}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
                            with get_conn() as conn:
                                log_stock_movement(conn, adj_sku, adj_type, int(adj_delta), ref_val, ref_val)
                            st.success(f"Logged {adj_type} ({int(adj_delta):+d}) for {adj_sku}.")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))

    st.subheader("Recent Stock Receipts & Adjustments")
    if movements_df.empty:
        st.info("No GRN receipts or adjustments logged yet.")
    else:
        st.dataframe(
            movements_df,
            alt="Twenty-five most recent GRN, return, and adjustment stock movements",
        )

with tab_catalog:
    st.subheader("Add New Product or Variant")
    st.caption("Onboard new items, sizes, colors, and barcodes directly from the store counter.")

    with st.form("catalog_form", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            brand = st.text_input("Brand", placeholder="e.g. Nike")
            category = st.text_input("Category", placeholder="e.g. Footwear")
            item_name = st.text_input("Item name", placeholder="e.g. Mercurial Vapor 15")
            sku = st.text_input("SKU", placeholder="e.g. FTW-NIK-MER-43-BLK")
        with c2:
            size = st.text_input("Size", placeholder="e.g. 43 or L")
            color = st.text_input("Color", placeholder="e.g. Black")
            barcode = st.text_input("Barcode (optional)", placeholder="e.g. 6001234567899")
            initial_qty = st.number_input("Opening stock qty", min_value=0, value=0, step=1)
        with c3:
            unit_cost = st.number_input("Unit cost (KES)", min_value=0.0, value=1000.0, step=50.0)
            unit_price = st.number_input("Selling price (KES)", min_value=1.0, value=1500.0, step=50.0)
            reorder_point = st.number_input("Reorder point", min_value=0, value=5, step=1)
            safety_stock = st.number_input("Safety stock", min_value=0, value=2, step=1)

        if st.form_submit_button("Save product & variant", type="primary", icon=":material/add_box:"):
            try:
                with get_conn() as conn:
                    created_sku = create_product_and_variant(
                        conn=conn,
                        brand=brand,
                        category=category,
                        item_name=item_name,
                        unit_cost=unit_cost,
                        unit_price=unit_price,
                        sku=sku,
                        size=size,
                        color=color,
                        barcode=barcode,
                        reorder_point=int(reorder_point),
                        safety_stock=int(safety_stock),
                        initial_qty=int(initial_qty),
                    )
                st.success(f"Added variant {created_sku} to catalog.")
                st.rerun()
            except (ValueError, sqlite3.IntegrityError) as exc:
                st.error(f"Could not save variant: {exc}")

    with get_conn() as conn:
        catalog_df = load_stock(conn)
    st.subheader("Active Product Catalog")
    st.dataframe(
        catalog_df,
        alt="Active product variants with barcodes, pricing, and reorder thresholds",
    )
