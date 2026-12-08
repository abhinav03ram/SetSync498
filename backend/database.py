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
    if "created_by" not in festival_columns:
        db.execute("ALTER TABLE festivals ADD COLUMN created_by TEXT REFERENCES users(id)")
    for table, additions in (
        ("meetups", ("marker", "title")),
        ("meetup_change_proposals", ("original_marker", "proposed_marker")),
    ):
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for column in additions:
            if column not in columns:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    # Group-added stages and performances. NULL group_id means a published
    # (seeded) row that every group at the festival sees.
    for table in ("stages", "performances"):
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        if "group_id" not in columns:
            db.execute(f"ALTER TABLE {table} ADD COLUMN group_id TEXT REFERENCES groups(id) ON DELETE CASCADE")
        if "created_by" not in columns:
            db.execute(f"ALTER TABLE {table} ADD COLUMN created_by TEXT REFERENCES users(id)")
        # Created here, not in schema.sql, because older files only get the column above.
        db.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_group_id ON {table}(group_id)")

    item_columns = {row["name"] for row in db.execute("PRAGMA table_info(schedule_items)")}
    for column in ("break_name", "break_location"):
        if column not in item_columns:
            db.execute(f"ALTER TABLE schedule_items ADD COLUMN {column} TEXT")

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
