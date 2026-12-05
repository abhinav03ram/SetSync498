import sqlite3
from contextlib import contextmanager
from pathlib import Path
from . import config

def connect(path=None):
    path = Path(path or config.DATABASE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    return db

def initialize(path=None):
    with transaction(path) as db:
        db.executescript(Path(__file__).with_name("schema.sql").read_text())
        migrate(db)

def migrate(db):
    """Add columns introduced after a database file was first created."""
    festival_columns = {row["name"] for row in db.execute("PRAGMA table_info(festivals)")}
    if "timezone" not in festival_columns:
        db.execute("ALTER TABLE festivals ADD COLUMN timezone TEXT NOT NULL DEFAULT 'UTC'")

@contextmanager
def transaction(path=None):
    db = connect(path)
    try:
        with db:
            yield db
    finally:
        db.close()

if __name__ == "__main__":
    initialize()
