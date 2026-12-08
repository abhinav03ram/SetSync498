import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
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
    db.execute("BEGIN IMMEDIATE")
    festival_columns = {row["name"] for row in db.execute("PRAGMA table_info(festivals)")}
    if "timezone" not in festival_columns:
        db.execute("ALTER TABLE festivals ADD COLUMN timezone TEXT NOT NULL DEFAULT 'UTC'")
    if "created_by" not in festival_columns:
        db.execute("ALTER TABLE festivals ADD COLUMN created_by TEXT REFERENCES users(id)")
    batch_columns = {row["name"] for row in db.execute("PRAGMA table_info(schedule_option_batches)")}
    if "diagnostics" not in batch_columns:
        db.execute(
            "ALTER TABLE schedule_option_batches ADD COLUMN diagnostics TEXT NOT NULL "
            "DEFAULT '[]' CHECK(json_valid(diagnostics))"
        )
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
    for column in ("break_name", "break_location", "marker"):
        if column not in item_columns:
            db.execute(f"ALTER TABLE schedule_items ADD COLUMN {column} TEXT")

    if "is_personal" not in item_columns:
        db.execute("ALTER TABLE schedule_items ADD COLUMN is_personal INTEGER NOT NULL DEFAULT 0 CHECK(is_personal IN (0,1))")
        # Old files stored generated assignments and personal rows together.
        # Snapshots are authoritative. Outside a snapshot only exact matches to
        # the applied option are classified as generated, to protect old edits.
        db.execute("""UPDATE schedule_items AS item SET is_personal=1
            WHERE item.user_id IS NOT NULL AND (
                EXISTS (SELECT 1 FROM personal_schedule_snapshots snapshot
                        WHERE snapshot.schedule_id=item.schedule_id AND snapshot.user_id=item.user_id)
                OR NOT EXISTS (
                    SELECT 1 FROM schedule_options option, json_each(option.details_json, '$.items') generated
                    WHERE option.schedule_id=item.schedule_id AND generated.type='object'
                      AND json_extract(generated.value, '$.user_id')=item.user_id
                      AND json_extract(generated.value, '$.item_type')=item.item_type
                      AND json_extract(generated.value, '$.performance_id') IS item.performance_id
                      AND julianday(json_extract(generated.value, '$.start_time'))=julianday(item.start_time)
                      AND julianday(json_extract(generated.value, '$.end_time'))=julianday(item.end_time)
                )
            )""")
        restore_generated_splits(db)
    schedule_columns = {row["name"] for row in db.execute("PRAGMA table_info(schedules)")}
    if "revision" not in schedule_columns:
        db.execute("ALTER TABLE schedules ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")

def restore_generated_splits(db):
    """Restore optimizer assignments removed by the old personal snapshot write path."""
    records = db.execute(
        """SELECT s.id, g.festival_id, g.id AS group_id, option.details_json
           FROM schedules s JOIN groups g ON g.id=s.group_id
           JOIN schedule_options option ON option.rowid=(
               SELECT MAX(rowid) FROM schedule_options WHERE schedule_id=s.id
           )
           WHERE EXISTS (SELECT 1 FROM personal_schedule_snapshots WHERE schedule_id=s.id)"""
    ).fetchall()
    for record in records:
        details = json.loads(record["details_json"])
        items = details.get("items") if isinstance(details, dict) else None
        if not isinstance(items, list):
            continue
        owners = {row["user_id"] for row in db.execute(
            """SELECT snapshot.user_id FROM personal_schedule_snapshots snapshot
               JOIN group_members m ON m.user_id=snapshot.user_id AND m.group_id=?
               WHERE snapshot.schedule_id=?""", (record["group_id"], record["id"]),
        )}
        for item in items:
            if not isinstance(item, dict):
                continue
            owner = item.get("user_id")
            if not isinstance(owner, str) or owner not in owners:
                continue
            kind, performance_id = item.get("item_type"), item.get("performance_id")
            try:
                start, end = (datetime.fromisoformat(item[key]).astimezone(timezone.utc) for key in ("start_time", "end_time"))
            except (KeyError, TypeError, ValueError):
                continue
            if kind == "performance":
                if not isinstance(performance_id, str):
                    continue
                performance = db.execute(
                    """SELECT start_time, end_time FROM performances WHERE id=? AND festival_id=?
                       AND (group_id IS NULL OR group_id=?)""",
                    (performance_id, record["festival_id"], record["group_id"]),
                ).fetchone()
                if performance is None:
                    continue
                start = max(start, datetime.fromisoformat(performance["start_time"]))
                end = min(end, datetime.fromisoformat(performance["end_time"]))
            elif kind not in ("break", "meetup") or performance_id is not None:
                continue
            if start < end:
                db.execute(
                    """INSERT INTO schedule_items (id,schedule_id,performance_id,user_id,item_type,start_time,end_time)
                       VALUES (?,?,?,?,?,?,?)""",
                    (str(uuid4()), record["id"], performance_id, owner, kind,
                     start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat()),
                )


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
