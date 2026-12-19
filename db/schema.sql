PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
    product_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    brand           TEXT NOT NULL,
    category        TEXT NOT NULL,
    item_name       TEXT NOT NULL,
    unit_cost       REAL NOT NULL,
    unit_price      REAL NOT NULL,
    active          INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS variants (
    sku             TEXT PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES products(product_id),
    size            TEXT NOT NULL,
    color           TEXT NOT NULL,
    barcode         TEXT UNIQUE,
    reorder_point   INTEGER DEFAULT 5,
    safety_stock    INTEGER DEFAULT 2
);

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    phone           TEXT,
    lead_time_days  INTEGER DEFAULT 7
);

CREATE TABLE IF NOT EXISTS cash_sessions (
    session_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    cashier         TEXT NOT NULL,
    opened_at       TEXT NOT NULL,
    closed_at       TEXT,
    opening_float   REAL NOT NULL DEFAULT 0,
    expected_cash   REAL,
    actual_cash     REAL,
    status          TEXT DEFAULT 'OPEN'
);

CREATE TABLE IF NOT EXISTS sales (
    sale_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER REFERENCES cash_sessions(session_id),
    sold_at         TEXT NOT NULL,
    total_amount    REAL NOT NULL,
    discount_amount REAL DEFAULT 0,
    net_amount      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sale_items (
    sale_item_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id         INTEGER NOT NULL REFERENCES sales(sale_id),
    sku             TEXT NOT NULL REFERENCES variants(sku),
    qty             INTEGER NOT NULL,
    unit_price      REAL NOT NULL,
    unit_cost       REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id         INTEGER NOT NULL REFERENCES sales(sale_id),
    method          TEXT NOT NULL,
    amount          REAL NOT NULL,
    mpesa_ref       TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS stock_movements (
    movement_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    sku             TEXT NOT NULL REFERENCES variants(sku),
    movement_type   TEXT NOT NULL,
    qty_delta       INTEGER NOT NULL,
    reference_id    TEXT,
    created_at      TEXT NOT NULL,
    notes           TEXT
);

CREATE VIEW IF NOT EXISTS current_stock AS
SELECT
    v.sku,
    p.brand,
    p.category,
    p.item_name,
    v.size,
    v.color,
    p.unit_cost,
    p.unit_price,
    COALESCE(SUM(sm.qty_delta), 0) AS on_hand_qty,
    v.reorder_point
FROM variants v
JOIN products p ON v.product_id = p.product_id
LEFT JOIN stock_movements sm ON v.sku = sm.sku
GROUP BY v.sku;
