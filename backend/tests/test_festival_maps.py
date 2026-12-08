from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image

from backend.auth_utils import create_token
from backend.database import initialize, transaction
from backend.seed import seed, uid

BASE = "/api/v1"
WHEN = "2026-11-15T00:30:00-05:00"


def image_bytes(fmt="PNG", size=(32, 16), orientation=None):
    image = Image.new("RGB", size, "green")
    output = BytesIO()
    if orientation:
        image.getexif()[274] = orientation
    image.save(output, fmt, exif=image.getexif())
    return output.getvalue()


@pytest.fixture
def api(client, db_path):
    seed(db_path)

    def request(method, path, user=1, **kwargs):
        headers = {"Authorization": f"Bearer {create_token(uid(user))}"} if user else {}
        return client.request(method, BASE + path, headers=headers, **kwargs)

    return request


def create_festival(api, name="Weekend"):
    response = api("POST", "/festivals", json={"name": name, "timezone": "America/Detroit"})
    assert response.status_code == 200, response.text
    return response.json()


def create_group(api, festival, user=1):
    response = api("POST", "/groups", user=user, json={"name": f"Group {user}", "festival_id": festival["id"]})
    assert response.status_code == 200, response.text
    return f"/groups/{response.json()['id']}"


def upload(api, festival, data=None):
    response = api("PUT", f"/festivals/{festival['id']}/map", content=data or image_bytes())
    assert response.status_code == 200, response.text
    return response.json()["id"]


def pin(revision, x=0.25, y=0.75):
    return {"map_id": revision, "x": x, "y": y}


def create_meetup(api, group, **fields):
    response = api("POST", group + "/meetups", json={
        "location": "Food court", "title": "Dinner Reunion", "meetup_time": WHEN, **fields
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("fmt, mime", [("PNG", "image/png"), ("JPEG", "image/jpeg")])
def test_authorized_upload_download_and_persistence(api, db_path, fmt, mime):
    festival = create_festival(api)
    path = f"/festivals/{festival['id']}/map"
    assert api("GET", path).status_code == 204
    data = image_bytes(fmt)
    revision = upload(api, festival, data)
    initialize(db_path)
    with transaction(db_path) as db:
        stored = db.execute("SELECT * FROM festival_maps WHERE id=?", (revision,)).fetchone()
        assert stored["image_data"] == data
        assert stored["uploaded_by"] == uid(1)
        assert stored["created_at"]
    download = api("GET", path, user=2)
    assert download.content == data
    assert download.headers["content-type"] == mime
    assert download.headers["x-map-id"] == revision
    assert api("GET", path.removesuffix("/map")).json() == festival
    assert festival in api("GET", "/festivals").json()


def test_orientation_coordinates_follow_server_image(api):
    festival = create_festival(api)
    upload(api, festival, image_bytes("JPEG", orientation=6))
    data = api("GET", f"/festivals/{festival['id']}/map").content
    with Image.open(BytesIO(data)) as image:
        assert image.size == (16, 32)
        assert image.getexif().get(274, 1) == 1


def test_auth_and_group_isolation(api):
    festival = create_festival(api)
    group_a = create_group(api, festival)
    group_b = create_group(api, festival, user=2)
    path = f"/festivals/{festival['id']}/map"
    data = image_bytes()
    assert api("PUT", path, user=2, content=data).status_code == 403
    revision = upload(api, festival)
    assert api("PUT", path, user=2, content=data).status_code == 403
    assert api("PUT", path, user=None, content=data).status_code == 401
    assert api("GET", path, user=None).status_code == 401
    assert api("PUT", f"/festivals/{uid(10)}/map", content=data).status_code == 403
    for method in ("PUT", "GET"):
        assert api(method, f"/festivals/{uuid4()}/map", content=data).status_code == 404
        assert api(method, "/festivals/incorrect/map", content=data).status_code == 422
    meetup = create_meetup(api, group_a, marker=pin(revision))
    assert api("GET", path).content == api("GET", path, user=2).content
    assert api("GET", group_a + "/meetups", user=2).status_code == 403
    assert api("GET", group_b + "/meetups", user=2).json() == []
    assert api("GET", group_a + "/meetups").json() == [meetup]


@pytest.mark.parametrize("fmt,size,status", [
    ("GIF", (32, 16), 422), ("PNG", (4097, 1), 422), ("invalid", None, 422),
    ("truncated", None, 422), ("too_big", None, 413),
])
def test_upload_rejects_invalid_images(api, fmt, size, status):
    festival = create_festival(api)
    if size:
        data = image_bytes(fmt, size)
    elif fmt == "too_big":
        data = b"x" * (5 * 1024 * 1024 + 1)
    elif fmt == "truncated":
        data = image_bytes("JPEG")[:-12]
    else:
        data = b"not an image"
    path = f"/festivals/{festival['id']}/map"
    assert api("PUT", path, content=data).status_code == status
    assert api("GET", path).status_code == 204


def test_revision_replacement_and_marker_validation(api, db_path):
    festival = create_festival(api)
    group = create_group(api, festival)
    other = create_festival(api, name="Other")
    other_revision = upload(api, other)
    original = upload(api, festival)
    meetup = create_meetup(api, group, marker=pin(original, 0, 1))
    text_only = create_meetup(api, group)
    assert text_only["marker"] is None
    assert api("POST", group + f"/meetups/{meetup['id']}/respond", json={"response": "yes"}).status_code == 200
    replacement = upload(api, festival, image_bytes("JPEG"))
    path = f"/festivals/{festival['id']}/map"
    assert api("GET", path).headers["x-map-id"] == replacement
    assert api("GET", path, params={"revision": original}).content == image_bytes()
    assert api("GET", path, params={"revision": other_revision}).status_code == 404
    initialize(db_path)
    assert {**meetup, "my_response": "yes", "accepted_count": 1, "member_responses": {meetup["created_by"]: "yes"}} in api("GET", group + "/meetups").json()
    for invalid in (pin(replacement, -0.1), pin(replacement, y=1.1), pin(replacement, "NaN"),
                    pin(replacement, "Infinity"), {"map_id": replacement, "x": 0}, pin(other_revision),
                    pin(original), pin(str(uuid4()))):
        assert api("POST", group + "/meetups", json={
            "location": "Food court", "meetup_time": WHEN, "marker": invalid
        }).status_code == 422
    raw = ('{"location":"Food court","meetup_time":"%s","marker":{"map_id":"%s","x":NaN,"y":0}}'
           % (WHEN, replacement))
    assert api("POST", group + "/meetups", content=raw).status_code == 422


def test_marker_proposals_keep_approval_and_revision_rules(api, db_path):
    festival = create_festival(api)
    group = create_group(api, festival)
    group_id = group.split("/")[-1]
    with transaction(db_path) as db:
        db.execute("INSERT INTO group_members (group_id,user_id,joined_at) VALUES (?,?,?)", (group_id, uid(2), WHEN))
    first = upload(api, festival)
    original = pin(first)
    meetup = create_meetup(api, group, marker=original)
    proposal_path = group + f"/meetups/{meetup['id']}/proposals"

    def propose(body, user=1, status=200):
        result = api("POST", proposal_path, json=body, user=user)
        assert result.status_code == status, result.text
        return result.json()

    def vote(proposal, response):
        path = group + f"/meetup-proposals/{proposal['id']}/respond"
        return api("POST", path, json={"response": response}, user=2)

    def current():
        return api("GET", group + "/meetups").json()[0]["marker"]

    moved = pin(first, 1, 0)
    propose({"marker": moved}, user=3, status=403)
    pending = propose({"marker": moved})
    assert pending["original_marker"] == original and pending["proposed_marker"] == moved
    assert current() == original
    assert vote(pending, "rejected").json()["status"] == "rejected"
    assert current() == original
    pending = propose({"marker": moved})
    second = upload(api, festival)
    assert vote(pending, "accepted").status_code == 409
    assert current() == original
    propose({"marker": moved}, status=422)
    for body in ({"location": "East gate"}, {"meetup_time": "2026-11-15T01:00:00-05:00"}):
        pending = propose(body)
        assert pending["proposed_marker"] == original
        assert vote(pending, "accepted").json()["status"] == "accepted"
        assert current() == original
    pending = propose({"marker": pin(second)})
    assert vote(pending, "accepted").json()["status"] == "accepted"
    assert current() == pin(second)
    pending = propose({"marker": None})
    assert pending["proposed_marker"] is None
    assert vote(pending, "accepted").json()["status"] == "accepted"
    assert current() is None


def test_additive_migration_preserves_legacy_meetup_and_proposal(api, db_path):
    group = f"/groups/{uid(50)}"
    meetup = create_meetup(api, group)
    proposal = api("POST", group + f"/meetups/{meetup['id']}/proposals", json={"location": "Fountain"}).json()
    with transaction(db_path) as db:
        db.execute("DROP TABLE festival_maps")
        db.execute("ALTER TABLE festivals DROP COLUMN created_by")
        db.execute("ALTER TABLE meetups DROP COLUMN title")
        db.execute("ALTER TABLE meetups DROP COLUMN marker")
        db.execute("ALTER TABLE meetup_change_proposals DROP COLUMN original_marker")
        db.execute("ALTER TABLE meetup_change_proposals DROP COLUMN proposed_marker")
    initialize(db_path)
    initialize(db_path)
    assert api("GET", f"/festivals/{uid(10)}/map").status_code == 204
    assert api("GET", group + "/meetups").json()[0]["marker"] is None
    assert api("GET", group + "/meetup-proposals").json()[0] == proposal
    with transaction(db_path) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
