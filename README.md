# Nyanza Sports Hub

Local-first Point of Sale (POS), inventory control, daily close, and store analytics system built with Python, SQLite, Pandas, and Streamlit.

## Features

- **Checkout Desk**
  - Cash session management (open shift with float, close shift with expected vs. counted cash variance).
  - Multi-item shopping cart with barcode/SKU quick-scan and variant dropdown lookup.
  - Payment tracking across **M-Pesa** (with unique confirmation code validation), **Cash**, and **Card**.
  - Itemized receipt generation and `.txt` receipt download.
- **Store Pulse & Operations**
  - Real-time KPIs: Gross Revenue, Gross Profit, SKUs at/below reorder point, and Active Variants.
  - Payment rail breakdown, current stock & reorder status, and recent sales tables.
  - One-click **Daily Close & M-Pesa Audit** (exports daily CSV snapshots and flags missing M-Pesa refs or open shifts).
  - One-click **Restock PO Queue** generation and CSV download.
  - One-click **SQLite Hot Backup** to `data/backups/`.
- **Stock & GRN**
  - Log supplier deliveries (Goods Received Notes / GRN) directly from the UI.
  - Record customer **Returns** (`RETURN`) and **Stock Adjustments** (`ADJUSTMENT`) with non-negative stock guards.
- **Catalog**
  - Add new products and size/color/barcode variants with optional opening stock directly from the UI.

## Project Structure

```text
nyanza-sports-hub/
├── .streamlit/
│   └── config.toml          # Dark black & purple theme configuration
├── db/
│   └── schema.sql           # SQLite schema & current_stock view
├── docs/
│   └── PILOT_PROPOSAL.md    # 14-day store pilot proposal
├── src/
│   ├── etl/
│   │   ├── init_db.py       # Initialize SQLite database from schema.sql
│   │   ├── seed_data.py     # Seed initial products, variants, and stock
│   │   └── daily_close.py   # Daily CSV snapshot export & M-Pesa/session audit
│   ├── inventory/
│   │   └── reorder.py       # GRN logging & restock queue CSV export
│   └── pos/
│       ├── app.py           # Streamlit POS, Store Pulse, GRN & Catalog app
│       └── services.py      # Shared SQLite & store business logic
├── tests/
│   └── test_store.py        # Automated unittest suite
├── requirements.txt
└── README.md
```

## Quick Start

1. **Create and activate a virtual environment**
   ```bash
   python -m venv .venv
   # Windows (Git Bash)
   source .venv/Scripts/activate
   # Windows (PowerShell)
   .\.venv\Scripts\Activate.ps1
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Initialize and seed the database**
   ```bash
   python src/etl/init_db.py
   python src/etl/seed_data.py
   ```

4. **Launch the POS & Dashboard**
   ```bash
   streamlit run src/pos/app.py
   ```

## CLI Utilities

- **Generate Restock Queue CSV**
  ```bash
  python src/inventory/reorder.py
  ```
- **Run Daily Close & Audit**
  ```bash
  python src/etl/daily_close.py
  ```

## Running Tests

```bash
python -m unittest discover -s tests -v
```
