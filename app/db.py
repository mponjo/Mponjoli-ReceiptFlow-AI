"""SQLite storage, audit trail and backups."""
import os, json, sqlite3, threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("RECEIPTFLOW_DATA") or ROOT / "data")
FILES, REPORTS, BACKUPS = DATA / "receipts", DATA / "reports", DATA / "backups"
DB = DATA / "receiptflow.db"
_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, organization TEXT DEFAULT '', department TEXT DEFAULT '',
  period TEXT DEFAULT '', prepared_by TEXT DEFAULT '', reviewed_by TEXT DEFAULT '', approved_by TEXT DEFAULT '',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), source_name TEXT, page INTEGER DEFAULT 1,
  original_path TEXT, image_path TEXT, sha256 TEXT, phash TEXT,
  status TEXT NOT NULL DEFAULT 'queued',
  vendor TEXT DEFAULT '', receipt_no TEXT DEFAULT '', date TEXT DEFAULT '', currency TEXT DEFAULT 'TZS',
  amount INTEGER, subtotal INTEGER, vat INTEGER, description TEXT DEFAULT '', category TEXT DEFAULT '',
  confidence TEXT DEFAULT '{}', flags TEXT DEFAULT '[]', suggestions TEXT DEFAULT '{}', ocr_text TEXT DEFAULT '',
  approved_by TEXT DEFAULT '', approved_at TEXT DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS duplicates(
  id INTEGER PRIMARY KEY, a INTEGER NOT NULL, b INTEGER NOT NULL, reasons TEXT NOT NULL,
  decision TEXT NOT NULL DEFAULT 'open', decided_by TEXT DEFAULT '', decided_at TEXT DEFAULT '', UNIQUE(a,b));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, project_id INTEGER, receipt_id INTEGER, ts TEXT NOT NULL, user TEXT, action TEXT NOT NULL,
  field TEXT DEFAULT '', old TEXT DEFAULT '', new TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, fmt TEXT, path TEXT, total INTEGER, count INTEGER,
  fingerprint TEXT, created_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_receipts ON receipts(project_id, status);
CREATE INDEX IF NOT EXISTS ix_sha ON receipts(sha256);
"""


# added in v2.1 for bank and mobile-money transfer slips; older databases get the columns at start
TRANSFER_COLUMNS = dict(kind="TEXT NOT NULL DEFAULT 'receipt'", payer="TEXT DEFAULT ''", account="TEXT DEFAULT ''",
                        txn_type="TEXT DEFAULT ''", txn_time="TEXT DEFAULT ''", txn_status="TEXT DEFAULT ''")
# added in v3.0: the kind of paper, the goods bought and further details (litres, fee, time ...) as JSON, and the number of pages read together
DETAIL_COLUMNS = dict(doc_type="TEXT DEFAULT ''", items="TEXT DEFAULT '[]'", extra="TEXT DEFAULT '{}'", pages="INTEGER DEFAULT 1", part_of="INTEGER")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def conn():
    c = getattr(_local, "c", None)
    if c is None:
        c = sqlite3.connect(DB, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.c = c
    return c


def init():
    for d in (DATA, FILES, REPORTS, BACKUPS):
        d.mkdir(parents=True, exist_ok=True)
    existed = DB.exists()
    if existed:
        backup()
    conn().executescript(SCHEMA)
    have = {r["name"] for r in conn().execute("PRAGMA table_info(receipts)")}
    for name, kind in {**TRANSFER_COLUMNS, **DETAIL_COLUMNS}.items():
        if name not in have:
            conn().execute(f"ALTER TABLE receipts ADD COLUMN {name} {kind}")
    # work interrupted by a shutdown is picked up again
    conn().execute("UPDATE receipts SET status='queued' WHERE status='processing'")


def backup(keep=10):
    """Consistent copy of the database, made at every start."""
    target = BACKUPS / f"receiptflow_{datetime.now():%Y%m%d_%H%M%S}.db"
    out = sqlite3.connect(target)
    with out:
        conn().backup(out)
    out.close()
    for old in sorted(BACKUPS.glob("receiptflow_*.db"))[:-keep]:
        old.unlink()
    return target


def q(sql, *a):
    return [dict(r) for r in conn().execute(sql, a).fetchall()]


def one(sql, *a):
    r = conn().execute(sql, a).fetchone()
    return dict(r) if r else None


def run(sql, *a):
    return conn().execute(sql, a).lastrowid


def update(rid, **f):
    f = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in f.items()}
    conn().execute(f"UPDATE receipts SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), rid))


def log(project_id, receipt_id, user, action, field="", old="", new=""):
    run("INSERT INTO audit(project_id,receipt_id,ts,user,action,field,old,new) VALUES(?,?,?,?,?,?,?,?)",
        project_id, receipt_id, now(), user, action, field, "" if old is None else str(old), "" if new is None else str(new))
