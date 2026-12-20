"""Automated tests for Nyanza Sports Hub store services."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.pos.services import (
    backup_database,
    close_cash_session,
    create_product_and_variant,
    find_sku_by_query,
    get_conn,
    get_open_session,
    load_stock,
    log_stock_movement,
    open_cash_session,
    record_cart_sale,
)

SCHEMA_PATH = REPO_ROOT / "db" / "schema.sql"


class StoreServicesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.db_file = self.tmp_path / "test_nyanza.db"
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with closing(sqlite3.connect(self.db_file)) as conn:
            conn.executescript(schema_sql)
        with get_conn(self.db_file) as conn:
            create_product_and_variant(
                conn=conn,
                brand="Nike",
                category="Footwear",
                item_name="Mercurial Vapor",
                unit_cost=4000,
                unit_price=6500,
                sku="FTW-NIK-MER-42-BLK",
                size="42",
                color="Black",
                barcode="600100000001",
                reorder_point=3,
                safety_stock=1,
                initial_qty=10,
            )
            create_product_and_variant(
                conn=conn,
                brand="Adidas",
                category="Accessories",
                item_name="Shin Guards",
                unit_cost=500,
                unit_price=1000,
                sku="ACC-ADI-SHN-M-WHT",
                size="M",
                color="White",
                barcode="600100000002",
                reorder_point=5,
                safety_stock=2,
                initial_qty=6,
            )

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_open_and_close_cash_session(self) -> None:
        with get_conn(self.db_file) as conn:
            sid = open_cash_session(conn, "Jane", 2000.0)
            self.assertEqual(get_open_session(conn)["session_id"], sid)

            record_cart_sale(
                conn,
                sid,
                [{"sku": "ACC-ADI-SHN-M-WHT", "qty": 1}],
                discount=0.0,
                pay_method="CASH",
            )
            expected, variance = close_cash_session(conn, sid, actual_cash=2950.0)
            self.assertEqual(expected, 3000.0)
            self.assertEqual(variance, -50.0)
            self.assertIsNone(get_open_session(conn))

    def test_multi_item_cart_sale_and_duplicate_mpesa_rejected(self) -> None:
        with get_conn(self.db_file) as conn:
            sid = open_cash_session(conn, "Main Counter", 1000.0)
            receipt = record_cart_sale(
                conn,
                sid,
                [
                    {"sku": "FTW-NIK-MER-42-BLK", "qty": 2},
                    {"sku": "ACC-ADI-SHN-M-WHT", "qty": 1},
                ],
                discount=500.0,
                pay_method="MPESA",
                mpesa_ref="tj94k8l2p1",
            )
            self.assertEqual(receipt["total_amount"], 14000.0)
            self.assertEqual(receipt["net_amount"], 13500.0)
            self.assertEqual(receipt["mpesa_ref"], "TJ94K8L2P1")

            stock = load_stock(conn).set_index("sku")
            self.assertEqual(int(stock.loc["FTW-NIK-MER-42-BLK", "on_hand_qty"]), 8)
            self.assertEqual(int(stock.loc["ACC-ADI-SHN-M-WHT", "on_hand_qty"]), 5)

            with self.assertRaises(sqlite3.IntegrityError):
                record_cart_sale(
                    conn,
                    sid,
                    [{"sku": "ACC-ADI-SHN-M-WHT", "qty": 1}],
                    discount=0.0,
                    pay_method="MPESA",
                    mpesa_ref="TJ94K8L2P1",
                )

    def test_insufficient_stock_rejected(self) -> None:
        with get_conn(self.db_file) as conn:
            sid = open_cash_session(conn, "Main Counter", 1000.0)
            with self.assertRaisesRegex(ValueError, "Insufficient stock"):
                record_cart_sale(
                    conn,
                    sid,
                    [{"sku": "ACC-ADI-SHN-M-WHT", "qty": 99}],
                    discount=0.0,
                    pay_method="CASH",
                )

    def test_barcode_and_sku_lookup(self) -> None:
        with get_conn(self.db_file) as conn:
            df = load_stock(conn)
        self.assertEqual(find_sku_by_query(df, "600100000001"), "FTW-NIK-MER-42-BLK")
        self.assertEqual(find_sku_by_query(df, "acc-adi-shn-m-wht"), "ACC-ADI-SHN-M-WHT")
        self.assertIsNone(find_sku_by_query(df, "NONEXISTENT"))

    def test_grn_return_and_negative_adjustment_guard(self) -> None:
        with get_conn(self.db_file) as conn:
            log_stock_movement(conn, "ACC-ADI-SHN-M-WHT", "GRN", 4, "GRN-001", "Restock")
            log_stock_movement(conn, "ACC-ADI-SHN-M-WHT", "RETURN", 1, "RET-001", "Customer return")
            log_stock_movement(conn, "ACC-ADI-SHN-M-WHT", "ADJUSTMENT", -2, "ADJ-001", "Damaged")
            stock = load_stock(conn).set_index("sku")
            self.assertEqual(int(stock.loc["ACC-ADI-SHN-M-WHT", "on_hand_qty"]), 9)

            with self.assertRaisesRegex(ValueError, "negative"):
                log_stock_movement(conn, "ACC-ADI-SHN-M-WHT", "ADJUSTMENT", -50, "ADJ-002", "Invalid")

    def test_backup_database(self) -> None:
        backup_file = backup_database(db_path=self.db_file, backup_dir=self.tmp_path / "backups")
        self.assertTrue(backup_file.exists())
        with closing(sqlite3.connect(backup_file)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM variants").fetchone()[0]
        self.assertEqual(count, 2)


if __name__ == "__main__":
    unittest.main()
