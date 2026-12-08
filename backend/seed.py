"""Fictional Electric Forest sample; never a real festival lineup."""
from uuid import UUID
from .database import initialize, transaction
from .auth_utils import hash_password

def uid(number):
    return str(UUID(int=number))

def seed(path=None):
    initialize(path)
    now = "2026-11-12T12:00:00+00:00"
    with transaction(path) as db:
        for i, name in enumerate(["Alex", "Sam", "Jordan", "Daniel"], 1):
            if not db.execute("SELECT 1 FROM users WHERE id=?", (uid(i),)).fetchone():
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (uid(i), name, name.lower()+"@example.com", hash_password("demo-password"), now))
        db.execute("INSERT OR IGNORE INTO festivals(id,name,location,start_date,end_date,timezone) VALUES (?,?,?,?,?,?)", (uid(10), "Electric Forest — fictional sample lineup", "Demo forest", "2026-11-12", "2026-11-13", "America/Detroit"))
        # Databases seeded before festivals had a timezone got the 'UTC' default.
        db.execute("UPDATE festivals SET timezone='America/Detroit' WHERE id=?", (uid(10),))
        for i in range(2):
            db.execute("INSERT OR IGNORE INTO stages(id,festival_id,name,location) VALUES (?,?,?,?)", (uid(20+i), uid(10), ["Grove", "Canopy"][i], "Demo grounds"))
        for i,name in enumerate(["Nova", "Echo", "Lumen", "Vale", "Kestrel", "Harbor", "Mira Sol"]):
            db.execute("INSERT OR IGNORE INTO artists VALUES (?,?,?)", (uid(30+i), name, None))
            hour=14+i//2
            db.execute("INSERT OR IGNORE INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", (uid(40+i), uid(10), uid(30+i), uid(20+i%2), f"2026-11-12T{hour}:00:00+00:00", f"2026-11-12T{hour+1}:00:00+00:00"))
        db.execute("INSERT OR IGNORE INTO groups VALUES (?,?,?,?,?)", (uid(50), "Forest Crew", uid(10), uid(1), now))
        for i in range(1,5):
            db.execute("INSERT OR IGNORE INTO group_members VALUES (?,?,?)", (uid(50), uid(i), now))
            for j in range(7):
                priority = "must_see" if (i in (1,2) and j==0) or (i==3 and j==1) else ["interested","skip"][(i+j)%2]
                db.execute("INSERT OR IGNORE INTO artist_preferences VALUES (?,?,?,?,?)", (uid(100+i*10+j), uid(50), uid(i), uid(30+j), priority))

        # A second, tiny festival to help exercise the Spotify import/matching UI.
        # Lineup is fictional (real artist name, fake schedule).
        db.execute(
            "INSERT OR IGNORE INTO festivals(id,name,location,start_date,end_date,timezone) VALUES (?,?,?,?,?,?)",
            (uid(1010), "YeezyFest — Spotify import smoke test", "Demo city", "2027-06-01", "2027-06-01", "America/Detroit"),
        )
        db.execute("UPDATE festivals SET timezone='America/Detroit' WHERE id=?", (uid(1010),))
        db.execute(
            "INSERT OR IGNORE INTO stages(id,festival_id,name,location) VALUES (?,?,?,?)",
            (uid(1020), uid(1010), "Main Stage", "Demo grounds"),
        )
        db.execute("INSERT OR IGNORE INTO artists VALUES (?,?,?)", (uid(1030), "Kanye West", None))
        db.execute(
            "INSERT OR IGNORE INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)",
            (uid(1040), uid(1010), uid(1030), uid(1020), "2027-06-01T20:00:00+00:00", "2027-06-01T21:15:00+00:00"),
        )
        db.execute("INSERT OR IGNORE INTO groups VALUES (?,?,?,?,?)", (uid(1050), "Yeezy Crew", uid(1010), uid(1), now))
        for i in range(1, 5):
            db.execute("INSERT OR IGNORE INTO group_members VALUES (?,?,?)", (uid(1050), uid(i), now))
if __name__ == "__main__":
    seed()
