from pathlib import Path
import sqlite3

DB_PATH = Path("db/nyanza_sports.db")
SCHEMA_PATH = Path("db/schema.sql")

def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    print(f"Initialized database at {DB_PATH}")

if __name__ == "__main__":
    init_db()
