"""Seed Unity Music Festival, a fictional lineup with real artist names."""

import argparse
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from . import config
from .auth_utils import hash_password
from .database import initialize, transaction

FESTIVAL_NAME = "Unity Music Festival — MVP Demo"
GROUP_NAME = "Unity Crew"
ZONE = ZoneInfo("America/Chicago")
DATES = ("2027-06-12", "2027-06-13")
STAGES = ("Main Stage", "Horizon Stage", "Pulse Stage")
LOCAL_DATABASE = config.ROOT / "data/unity-mvp-demo.db"
LOCAL_PASSWORD = "unity-demo-2027"
LOCAL_ACCOUNTS = (
    ("Alex Rivera", "alex@unity.example"),
    ("Sam Bennett", "sam@unity.example"),
    ("Jordan Lee", "jordan@unity.example"),
    ("Morgan Chen", "morgan@unity.example"),
)

# Each tuple is (stage index, artist, local start, local end).
LINEUP = (
    (
        (0, "Tate McRae", "14:00", "15:00"),
        (1, "Glass Animals", "14:00", "15:00"),
        (2, "John Summit", "14:00", "15:00"),
        (1, "Hozier", "15:00", "16:00"),
        (0, "Sabrina Carpenter", "15:10", "16:10"),
        (2, "Dom Dolla", "15:10", "16:10"),
        (1, "Tame Impala", "16:10", "17:10"),
        (0, "Dua Lipa", "16:20", "17:20"),
        (2, "Disclosure", "16:20", "17:20"),
        (2, "FISHER", "17:50", "18:50"),
        (0, "SZA", "18:00", "19:15"),
        (1, "The 1975", "18:00", "19:15"),
        (0, "The Weeknd", "19:30", "21:00"),
        (1, "Tyler, The Creator", "19:30", "21:00"),
        (2, "Fred again..", "19:30", "21:00"),
    ),
    (
        (0, "Olivia Rodrigo", "14:00", "15:00"),
        (1, "Arctic Monkeys", "14:00", "15:00"),
        (2, "Martin Garrix", "14:00", "15:00"),
        (0, "Billie Eilish", "15:00", "16:05"),
        (1, "Glass Animals", "15:10", "16:10"),
        (2, "Swedish House Mafia", "15:10", "16:10"),
        (0, "Doja Cat", "16:20", "17:20"),
        (1, "Post Malone", "16:20", "17:20"),
        (2, "Calvin Harris", "16:20", "17:20"),
        (0, "Tate McRae", "18:00", "19:00"),
        (1, "Tame Impala", "18:00", "19:00"),
        (2, "Disclosure", "18:00", "19:00"),
        (0, "Travis Scott", "19:15", "20:45"),
        (1, "Coldplay", "19:15", "20:45"),
        (2, "John Summit", "19:15", "20:45"),
    ),
)

# (must-see, interested), in organizer / member argument order.
# Every remaining artist is explicitly marked skip.
PROFILES = (
    (
        ("Sabrina Carpenter", "Dua Lipa", "SZA", "The Weeknd"),
        ("Tate McRae", "Olivia Rodrigo", "Billie Eilish", "Doja Cat", "Post Malone", "Coldplay"),
    ),
    (
        ("Hozier", "Tame Impala", "The 1975", "Tyler, The Creator"),
        ("Glass Animals", "Arctic Monkeys", "Coldplay", "Billie Eilish", "Post Malone"),
    ),
    (
        ("Dom Dolla", "Disclosure", "FISHER", "Fred again.."),
        ("John Summit", "Martin Garrix", "Swedish House Mafia", "Calvin Harris"),
    ),
    (
        ("Dom Dolla", "SZA", "FISHER", "The Weeknd", "Fred again.."),
        ("Tate McRae", "Dua Lipa", "John Summit", "Disclosure", "Doja Cat", "Post Malone",
         "Travis Scott", "Calvin Harris", "Olivia Rodrigo", "Billie Eilish"),
    ),
)


def demo_id(key):
    return str(uuid5(NAMESPACE_URL, f"setsync/mvp-demo/unity-2027/{key}"))


FESTIVAL_ID = demo_id("festival")
GROUP_ID = demo_id("group")


def utc_time(day, clock):
    local = datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ZONE)
    return local.astimezone(timezone.utc).isoformat()


def resolve_users(db, emails):
    users, missing = [], []
    for email in emails:
        row = db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if row is None:
            missing.append(email)
        else:
            users.append(row["id"])
    if missing:
        raise ValueError("No existing account for " + ", ".join(missing))
    return users


def demo_exists(db):
    festival = db.execute("SELECT 1 FROM festivals WHERE id=?", (FESTIVAL_ID,)).fetchone()
    group = db.execute("SELECT 1 FROM groups WHERE id=?", (GROUP_ID,)).fetchone()
    return festival is not None or group is not None


def insert_demo(db, users):
    now = datetime.now(timezone.utc).isoformat()
    db.execute(
        """INSERT INTO festivals(id,name,location,start_date,end_date,timezone)
           VALUES (?,?,?,?,?,?)""",
        (FESTIVAL_ID, FESTIVAL_NAME, "Chicago, IL", *DATES, ZONE.key),
    )
    stage_ids = [demo_id(f"stage/{name}") for name in STAGES]
    db.executemany(
        "INSERT INTO stages(id,festival_id,name) VALUES (?,?,?)",
        [(stage_id, FESTIVAL_ID, name) for stage_id, name in zip(stage_ids, STAGES)],
    )
    artists = {artist: demo_id(f"artist/{artist}") for day in LINEUP for _, artist, _, _ in day}
    db.executemany("INSERT INTO artists(id,name) VALUES (?,?)",
                   [(artist_id, artist) for artist, artist_id in artists.items()])
    for day, sets in zip(DATES, LINEUP):
        db.executemany(
            """INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time)
               VALUES (?,?,?,?,?,?)""",
            [(demo_id(f"set/{day}/{artist}"), FESTIVAL_ID, artists[artist], stage_ids[stage],
              utc_time(day, start), utc_time(day, end)) for stage, artist, start, end in sets],
        )
    db.execute(
        "INSERT INTO groups(id,name,festival_id,creator_id,created_at) VALUES (?,?,?,?,?)",
        (GROUP_ID, GROUP_NAME, FESTIVAL_ID, users[0], now),
    )
    db.executemany(
        "INSERT INTO group_members(group_id,user_id,joined_at) VALUES (?,?,?)",
        [(GROUP_ID, user_id, now) for user_id in users],
    )
    for user_id, (must_see, interested) in zip(users, PROFILES):
        db.executemany(
            """INSERT INTO artist_preferences(id,group_id,user_id,artist_id,priority)
               VALUES (?,?,?,?,?)""",
            [(demo_id(f"preference/{user_id}/{artist_id}"), GROUP_ID, user_id, artist_id,
              "must_see" if artist in must_see else "interested" if artist in interested else "skip")
             for artist, artist_id in artists.items()],
        )


def seed(organizer_email, member_emails, path=None, *, dry_run=False):
    emails = [email.strip().lower() for email in (organizer_email, *member_emails)]
    if len(emails) != 4 or len(set(emails)) != 4 or not all(emails):
        raise ValueError("Provide four distinct existing account emails")
    path = Path(path or config.DATABASE_PATH).resolve()
    if not path.is_file():
        raise ValueError(f"Database does not exist: {path}")

    if dry_run:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            resolve_users(db, emails)
            return "exists" if demo_exists(db) else "ready"

    with transaction(path) as db:
        db.execute("BEGIN IMMEDIATE")
        users = resolve_users(db, emails)
        if demo_exists(db):
            return "exists"
        insert_demo(db, users)
    return "created"


def seed_local(path):
    """Publish a complete new database without replacing a file at the destination."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / "unity.db"
        initialize(staged)
        with transaction(staged) as db:
            now = datetime.now(timezone.utc).isoformat()
            users = []
            for name, email in LOCAL_ACCOUNTS:
                user_id = demo_id(f"local-user/{email}")
                db.execute("INSERT INTO users(id,name,email,password_hash,created_at) VALUES (?,?,?,?,?)",
                           (user_id, name, email, hash_password(LOCAL_PASSWORD), now))
                users.append(user_id)
            insert_demo(db, users)
        try:
            path.hardlink_to(staged)
        except FileExistsError:
            raise ValueError(f"Database already exists: {path}. Reuse it or choose a new demo path.") from None
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-demo", action="store_true", help="Create a new database with named local demo accounts")
    parser.add_argument("--organizer-email", help="Existing account for Member A")
    parser.add_argument("--member-emails", nargs=3, metavar="EMAIL",
                        help="Existing accounts for Members B, C and D, in that order")
    parser.add_argument("--database-path", type=Path, help="Override SETSYNC_DATABASE_PATH")
    parser.add_argument("--dry-run", action="store_true", help="Check accounts and demo IDs read-only")
    args = parser.parse_args()
    try:
        if args.local_demo:
            if args.organizer_email or args.member_emails or args.dry_run:
                parser.error("--local-demo uses its own accounts and requires a new database path")
            path = seed_local(args.database_path or LOCAL_DATABASE)
            print(f"Created Unity Music Festival — MVP Demo and Unity Crew in {path}")
            for role, (name, email) in zip("ABCD", LOCAL_ACCOUNTS):
                print(f"{role} — {name} <{email}>")
            print(f"Password for all four local accounts: {LOCAL_PASSWORD}")
            return
        if not args.organizer_email or not args.member_emails:
            parser.error("Supply --organizer-email and --member-emails, or use --local-demo")
        status = seed(args.organizer_email, args.member_emails, args.database_path, dry_run=args.dry_run)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Demo seed failed: {error}\n")
    print({
        "exists": "Unity demo already exists. Existing records were preserved.",
        "ready": "All four accounts found. Ready to create Unity Music Festival and Unity Crew.",
        "created": "Created Unity Music Festival — MVP Demo and Unity Crew.",
    }[status])


if __name__ == "__main__":
    main()
