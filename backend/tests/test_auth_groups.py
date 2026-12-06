from datetime import datetime
from uuid import uuid4

import pytest
from backend.database import transaction
from backend.auth_utils import create_token, verify_password

BASE = "/api/v1"


def register(client, name="Owner"):
    response = client.post(BASE + "/auth/register", json=dict(name=name, email=f"{name}@example.com", password="password123"))
    assert response.status_code == 200, response.text
    data = response.json()
    return data["user"], {"Authorization": "Bearer " + data["access_token"]}


@pytest.fixture
def setup(client):
    owner, auth = register(client)
    guest, guest_auth = register(client, "Guest")
    stranger, stranger_auth = register(client, "Stranger")
    festival = str(uuid4())
    with transaction() as db:
        db.execute("INSERT INTO festivals(id,name) VALUES (?,?)", (festival, "Festival"))
    response = client.post(BASE + "/groups", headers=auth, json=dict(name="Friends", festival_id=festival))
    assert response.status_code == 200, response.text
    return owner, auth, guest, guest_auth, stranger, stranger_auth, response.json()


def test_registration_login_and_persistence(client):
    response = client.post(BASE + "/auth/register", json=dict(name=" Alice ", email=" Alice@EXAMPLE.com ", password="password123"))
    assert response.status_code == 200
    data = response.json()
    assert data["user"]["name"] == "Alice"
    assert data["user"]["email"] == "alice@example.com"
    assert datetime.fromisoformat(data["user"]["created_at"].replace("Z", "+00:00")).tzinfo
    assert "password" not in response.text
    with transaction() as db:
        row = db.execute("SELECT * FROM users WHERE id=?", (data["user"]["id"],)).fetchone()
        assert verify_password("password123", row["password_hash"])
        assert row["password_hash"] != "password123"
    auth = {"Authorization": "Bearer " + data["access_token"]}
    assert client.get(BASE + "/users/me", headers=auth).json() == data["user"]
    assert client.post(BASE + "/auth/login", json=dict(email="ALICE@example.com", password="password123")).status_code == 200
    for email, password in [("alice@example.com", "wrong"), ("absent@example.com", "password123")]:
        assert client.post(BASE + "/auth/login", json=dict(email=email, password=password)).status_code == 401
    assert client.post(BASE + "/auth/register", json=dict(name="Other", email="ALICE@example.com", password="password123")).status_code == 409


@pytest.mark.parametrize("changes", [dict(name=" "), dict(email="invalid"), dict(password="        "), dict(password="short")])
def test_invalid_registration(client, changes):
    body = dict(name="Alice", email="alice@example.com", password="password123") | changes
    assert client.post(BASE + "/auth/register", json=body).status_code in (400, 422)
    with transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


@pytest.mark.parametrize("path", ["/users/me", "/groups", "/invitations"])
def test_auth_required(client, path):
    for headers in ({}, {"Authorization": "Bearer invalid"}, {"Authorization": "Bearer " + create_token(str(uuid4()))}, {"Authorization": "Bearer " + create_token(str(uuid4()), -1)}):
        assert client.get(BASE + path, headers=headers).status_code == 401


def test_group_isolation_and_creation(client, setup):
    owner, auth, guest, guest_auth, _, _, group = setup
    path = BASE + "/groups/" + group["id"]
    assert client.get(BASE + "/groups", headers=auth).json() == [group]
    assert client.get(BASE + "/groups", headers=guest_auth).json() == []
    assert client.get(path, headers=auth).json() == group
    members = client.get(path + "/members", headers=auth).json()
    assert [m["user_id"] for m in members] == [owner["id"]]
    for suffix in ("", "/members"):
        assert client.get(path + suffix, headers=guest_auth).status_code == 403
    assert client.post(BASE + "/groups", headers=auth, json=dict(name="Bad", festival_id=str(uuid4()))).status_code == 404
    assert client.post(BASE + "/groups", headers=auth, json=dict(name=" ", festival_id=group["festival_id"])).status_code == 400
    with transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM groups").fetchone()[0] == 1
        assert db.execute("SELECT user_id FROM group_members WHERE group_id=?", (group["id"],)).fetchone()[0] == owner["id"]


def test_invitation_accept_and_remove(client, setup):
    owner, auth, guest, guest_auth, _, stranger_auth, group = setup
    path = BASE + "/groups/" + group["id"]
    body = dict(email=guest["email"])
    assert client.post(path + "/invitations", headers=guest_auth, json=body).status_code == 403
    missing = client.post(path + "/invitations", headers=auth, json=dict(email="nobody@example.com"))
    assert missing.status_code == 404 and "No SetSync account" in missing.json()["message"]
    invitation = client.post(path + "/invitations", headers=auth, json=body)
    assert invitation.status_code == 200, invitation.text
    invitation = invitation.json()
    assert invitation["status"] == "pending"
    # The invitee is not a member yet, so names must come with the invitation.
    assert (invitation["group_name"], invitation["invited_by_name"], invitation["invited_user_name"]) == ("Friends", "Owner", "Guest")
    assert client.post(path + "/invitations", headers=auth, json=body).status_code == 409
    assert client.get(BASE + "/invitations", headers=auth).json() == []
    assert client.get(BASE + "/invitations", headers=guest_auth).json() == [invitation]
    action = BASE + "/invitations/" + invitation["id"]
    for suffix in ("/accept", "/reject"):
        assert client.post(action + suffix, headers=stranger_auth).status_code == 403
    assert client.post(action + "/accept", headers=guest_auth).json()["status"] == "accepted"
    for suffix in ("/accept", "/reject"):
        assert client.post(action + suffix, headers=guest_auth).status_code == 409
    assert client.get(path, headers=guest_auth).status_code == 200
    members = {m["user_id"]: (m["name"], m["email"]) for m in client.get(path + "/members", headers=guest_auth).json()}
    assert members == {owner["id"]: ("Owner", "owner@example.com"), guest["id"]: ("Guest", "guest@example.com")}
    assert client.post(path + "/invitations", headers=auth, json=body).status_code == 409
    assert client.delete(path + "/members/" + owner["id"], headers=auth).status_code == 400
    assert client.delete(path + "/members/" + guest["id"], headers=guest_auth).status_code == 403
    response = client.delete(path + "/members/" + guest["id"], headers=auth)
    assert response.status_code == 200 and response.json() is None
    assert client.get(path, headers=guest_auth).status_code == 403
    assert client.delete(path + "/members/" + guest["id"], headers=auth).status_code == 404
    with transaction() as db:
        assert db.execute("SELECT status FROM invitations WHERE id=?", (invitation["id"],)).fetchone()[0] == "accepted"
        assert db.execute("SELECT COUNT(*) FROM group_members WHERE group_id=?", (group["id"],)).fetchone()[0] == 1


def test_reject_and_group_scoping(client, setup):
    _, auth, guest, guest_auth, _, _, group = setup
    path = BASE + "/groups/" + group["id"]
    # Emails match regardless of case and surrounding spaces.
    invitation = client.post(path + "/invitations", headers=auth, json=dict(email="  " + guest["email"].upper() + " ")).json()
    assert invitation["invited_user_id"] == guest["id"]
    action = BASE + "/invitations/" + invitation["id"]
    rejected = client.post(action + "/reject", headers=guest_auth).json()
    assert (rejected["status"], rejected["group_name"], rejected["invited_by_name"]) == ("rejected", "Friends", "Owner")
    assert client.post(action + "/accept", headers=guest_auth).status_code == 409
    assert client.get(path, headers=guest_auth).status_code == 403
    assert client.post(BASE + "/invitations/" + str(uuid4()) + "/accept", headers=guest_auth).status_code == 404
    other = client.post(BASE + "/groups", headers=guest_auth, json=dict(name="Other", festival_id=group["festival_id"])).json()
    assert client.get(BASE + "/groups/" + other["id"], headers=auth).status_code == 403
    assert client.delete(BASE + "/groups/" + other["id"] + "/members/" + guest["id"], headers=auth).status_code == 403
