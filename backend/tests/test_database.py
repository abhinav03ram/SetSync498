import sqlite3
import pytest
from backend.database import initialize, transaction
from backend.seed import seed, uid

def test_schema(db_path):
    with transaction(db_path) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert names == {'festival_maps', 'personal_schedule_snapshots', 'personal_schedule_revisions', 'group_schedule_revisions', 'meetup_change_proposals', 'meetup_proposal_votes', 'meetup_responses', 'schedules', 'stages', 'artist_preferences', 'schedule_options', 'schedule_option_batches', 'schedule_items', 'meetups', 'spotify_connections', 'spotify_imported_artists', 'performances', 'scheduling_constraints', 'groups', 'festivals', 'group_members', 'invitations', 'users', 'artists'}
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO stages(id,festival_id,name,location) VALUES ('x','missing','stage',NULL)")

def test_rollback(db_path):
    with pytest.raises(RuntimeError):
        with transaction(db_path) as db:
            db.execute("INSERT INTO artists VALUES ('x','Test',NULL)")
            raise RuntimeError()
    with transaction(db_path) as db:
        assert db.execute("SELECT count(*) FROM artists").fetchone()[0] == 0

def test_seed(db_path):
    seed(db_path)
    with transaction(db_path) as db:
        before = list(db.execute("SELECT * FROM users"))
    seed(db_path)
    with transaction(db_path) as db:
        assert [tuple(r) for r in before] == [tuple(r) for r in db.execute("SELECT * FROM users")]
        # The Electric Forest sample has 7 sets; the Spotify smoke-test festival adds one more.
        assert db.execute("SELECT count(*) FROM performances WHERE festival_id=?", (uid(10),)).fetchone()[0] == 7
        assert db.execute("SELECT count(*) FROM performances").fetchone()[0] == 8
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

def test_old_database_gains_festival_timezone(tmp_path):
    path = tmp_path / "old.db"
    with transaction(path) as db:
        db.execute("CREATE TABLE festivals (id TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT, start_date TEXT, end_date TEXT)")
        db.execute("INSERT INTO festivals VALUES ('f','Old Fest',NULL,NULL,NULL)")
    initialize(path)
    initialize(path)  # running again must not fail
    with transaction(path) as db:
        assert db.execute("SELECT timezone FROM festivals WHERE id='f'").fetchone()[0] == "UTC"

def test_seed_sets_demo_festival_timezone(db_path):
    seed(db_path)
    with transaction(db_path) as db:
        assert db.execute("SELECT timezone FROM festivals").fetchone()[0] == "America/Detroit"


def test_existing_option_batches_gain_diagnostics(db_path):
    seed(db_path)
    with transaction(db_path) as db:
        db.execute("ALTER TABLE schedule_option_batches DROP COLUMN diagnostics")
        db.execute("INSERT INTO schedule_option_batches VALUES (?, ?, ?)", (uid(50), "old-digest", "[]"))

    initialize(db_path)
    initialize(db_path)
    with transaction(db_path) as db:
        batch = db.execute("SELECT * FROM schedule_option_batches").fetchone()
        assert dict(batch) == {"group_id": uid(50), "input_digest": "old-digest", "option_ids": "[]", "diagnostics": "[]"}
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE schedule_option_batches SET diagnostics='invalid JSON'")


def test_existing_schedule_data_survives_history_schema_upgrade(db_path):
    seed(db_path)
    from backend.seed import uid

    with transaction(db_path) as db:
        db.execute("DROP TABLE personal_schedule_revisions")
        db.execute("DROP TABLE personal_schedule_snapshots")
        db.execute("ALTER TABLE schedule_items DROP COLUMN break_name")
        db.execute("ALTER TABLE schedule_items DROP COLUMN break_location")
        db.execute("INSERT INTO schedules (id, group_id, name, created_by, created_at, is_active) VALUES (?,?,?,?,?,1)",
                   (uid(60), uid(50), "Existing plan", uid(1), "2026-11-12T12:00:00Z"))
        db.execute("INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time) VALUES (?,?,NULL,?,'break',?,?)",
                   (uid(70), uid(60), uid(2), "2026-11-12T13:00:00Z", "2026-11-12T14:00:00Z"))
    initialize(db_path)
    initialize(db_path)
    with transaction(db_path) as db:
        row = db.execute("SELECT id, break_name, break_location FROM schedule_items").fetchone()
        assert tuple(row) == (uid(70), None, None)
        assert db.execute("SELECT COUNT(*) FROM personal_schedule_snapshots").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM personal_schedule_revisions").fetchone()[0] == 0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_unified_schedule_migration_keeps_generated_splits_and_private_rows(db_path):
    import json

    from backend.seed import uid

    seed(db_path)
    start, end = "2026-11-12T14:00:00+00:00", "2026-11-12T15:00:00+00:00"
    schedule, private, uncustomized = uid(60), uid(2), uid(3)
    with transaction(db_path) as db:
        db.execute("ALTER TABLE schedules DROP COLUMN revision")
        db.execute("ALTER TABLE schedule_items DROP COLUMN is_personal")
        db.execute("ALTER TABLE schedule_items DROP COLUMN marker")
        db.execute("DROP TABLE group_schedule_revisions")
        db.execute(
            "INSERT INTO schedules VALUES (?,?,?,?,?,1)",
            (schedule, uid(50), "Old optimized plan", uid(1), start),
        )
        db.execute("INSERT INTO personal_schedule_snapshots VALUES (?,?)", (schedule, private))
        generated = [
            {"user_id": owner, "item_type": "performance", "performance_id": uid(41), "start_time": start, "end_time": end}
            for owner in (private, uncustomized)
        ]
        db.execute("INSERT INTO schedule_options VALUES (?,?,?,?,?,?)",
                   (uid(61), uid(50), schedule, "balanced", 1, json.dumps({"items": generated})))
        db.execute(
            """INSERT INTO schedule_items (id,schedule_id,performance_id,user_id,item_type,start_time,end_time,break_name)
               VALUES (?,?,NULL,?,'break',?,?,'Private'), (?,?,?,?,'performance',?,?,NULL)""",
            (uid(63), schedule, private, start, end, uid(64), schedule, uid(41), uncustomized, start, end),
        )
    initialize(db_path)
    initialize(db_path)
    with transaction(db_path) as db:
        rows = db.execute("SELECT user_id,item_type,is_personal,marker FROM schedule_items ORDER BY user_id, is_personal")
        assert [tuple(row) for row in rows] == [
            (private, "performance", 0, None), (private, "break", 1, None),
            (uncustomized, "performance", 0, None),
        ]
        assert db.execute("SELECT revision FROM schedules").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM group_schedule_revisions").fetchone()[0] == 0
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
