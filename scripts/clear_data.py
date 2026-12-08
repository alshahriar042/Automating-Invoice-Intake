"""Clear all invoice data from the local app database (fresh start).

- The database file is located from the app's own configuration
  (DATABASE_URL / settings), so this always clears the database the app
  is actually using — never a hardcoded path.
- Backs up the SQLite DB file first (invoice_intake_backup_<ts>.db next
  to the database).
- Deletes all rows from invoices, invoice_lines, processing_logs and resets
  the autoincrement counters.
- Removes uploaded copies in the configured uploads dir (originals in
  invoices/ and the supplied accounting_api.py are never touched).
Run from the project root:  python scripts/clear_data.py
"""
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
UPLOADS = settings.upload_dir


def _db_path() -> Path:
    url = settings.database_url
    if not url.startswith("sqlite:///"):
        raise SystemExit(f"clear_data.py only supports SQLite DATABASE_URL, got: {url}")
    path = Path(url[len("sqlite:///"):])
    return path if path.is_absolute() else (BASE / path).resolve()


def main():
    db = _db_path()
    if not db.exists():
        print(f"No database found at {db} — nothing to clear.")
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = db.with_name(f"invoice_intake_backup_{stamp}.db")
    shutil.copy2(db, backup)
    print(f"Backup saved: {backup.name}")

    con = sqlite3.connect(db)
    cur = con.cursor()
    before = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("invoices", "invoice_lines", "processing_logs")}
    print("Before:", before)
    for t in ("invoice_lines", "processing_logs", "invoices"):
        cur.execute(f"DELETE FROM {t}")
    if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                   "AND name='sqlite_sequence'").fetchone():
        cur.execute("DELETE FROM sqlite_sequence WHERE name IN "
                    "('invoices','invoice_lines','processing_logs')")
    con.commit()
    after = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ("invoices", "invoice_lines", "processing_logs")}
    con.execute("VACUUM")
    con.close()
    print("After:", after)

    removed = 0
    if UPLOADS.exists():
        for f in UPLOADS.iterdir():
            if f.is_file():
                f.unlink()
                removed += 1
    print(f"Removed {removed} uploaded file copie(s) from {UPLOADS}/")


if __name__ == "__main__":
    main()
