import sqlite3
import pytest
from backend.database import initialize, transaction
from backend.seed import seed

def test_schema(db_path):
    with transaction(db_path) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert names == {'festival_maps', 'personal_schedule_snapshots', 'personal_schedule_revisions', 'meetup_change_proposals', 'meetup_proposal_votes', 'meetup_responses', 'schedules', 'stages', 'artist_preferences', 'schedule_options', 'schedule_items', 'meetups', 'spotify_connections', 'spotify_imported_artists', 'performances', 'scheduling_constraints', 'groups', 'festivals', 'group_members', 'invitations', 'users', 'artists'}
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
        assert db.execute("SELECT count(*) FROM performances").fetchone()[0] == 7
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


def test_existing_schedule_data_survives_history_schema_upgrade(db_path):
    seed(db_path)
    from backend.seed import uid

    with transaction(db_path) as db:
        db.execute("DROP TABLE personal_schedule_revisions")
        db.execute("DROP TABLE personal_schedule_snapshots")
        db.execute("ALTER TABLE schedule_items DROP COLUMN break_name")
        db.execute("ALTER TABLE schedule_items DROP COLUMN break_location")
        db.execute("INSERT INTO schedules VALUES (?,?,?,?,?,1)",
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
