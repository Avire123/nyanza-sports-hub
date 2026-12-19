from datetime import datetime
import sqlite3

DB_PATH = "db/nyanza_sports.db"

def seed() -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()

        # Supplier
        cur.execute(
            "INSERT INTO suppliers (name, phone, lead_time_days) VALUES (?, ?, ?)",
            ("Nairobi Sports Distributors", "0712000111", 5),
        )

        # Products
        products = [
            ("Nike", "Footwear", "Mercurial Vapor 15", 4500.0, 6800.0),
            ("Adidas", "Apparel", "Training Jersey", 1200.0, 2200.0),
            ("Mikasa", "Equipment", "Match Football Size 5", 1800.0, 3000.0),
        ]
        cur.executemany(
            "INSERT INTO products (brand, category, item_name, unit_cost, unit_price) VALUES (?, ?, ?, ?, ?)",
            products,
        )

        # Variants (SKU = CAT-BRD-ITM-SZ-CLR)
        variants = [
            ("FTB-NKE-MERC-41-BLK", 1, "41", "Black", "616000001001", 4, 2),
            ("FTB-NKE-MERC-42-BLK", 1, "42", "Black", "616000001002", 5, 2),
            ("APP-ADI-JRSY-L-NVY", 2, "L", "Navy", "616000002001", 6, 3),
            ("EQP-MIK-FB5-STD-WHT", 3, "STD", "White", "616000003001", 5, 2),
        ]
        cur.executemany(
            "INSERT OR IGNORE INTO variants (sku, product_id, size, color, barcode, reorder_point, safety_stock) VALUES (?, ?, ?, ?, ?, ?, ?)",
            variants,
        )

        # Opening GRN stock movements
        movements = [
            ("FTB-NKE-MERC-41-BLK", "GRN", 8, "GRN-001", now, "Opening stock"),
            ("FTB-NKE-MERC-42-BLK", "GRN", 10, "GRN-001", now, "Opening stock"),
            ("APP-ADI-JRSY-L-NVY", "GRN", 15, "GRN-001", now, "Opening stock"),
            ("EQP-MIK-FB5-STD-WHT", "GRN", 12, "GRN-001", now, "Opening stock"),
        ]
        cur.executemany(
            "INSERT INTO stock_movements (sku, movement_type, qty_delta, reference_id, created_at, notes) VALUES (?, ?, ?, ?, ?, ?)",
            movements,
        )

        conn.commit()
    print("Seeded sample products, variants, and opening GRN stock.")

if __name__ == "__main__":
    seed()
