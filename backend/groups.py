"""SQLite-backed authentication, group membership, and invitations."""
import re
import sqlite3
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from .auth_utils import create_token, hash_password, verify_password
from .dependencies import current_user, get_db, require_creator, require_member
from .schemas import (
    AuthResponse, Group, GroupCreateRequest, GroupMember, Invitation,
    InvitationCreateRequest, LoginRequest, RegistrationRequest, User,
)

router = APIRouter(prefix="/api/v1", tags=["groups"])


def now():
    return datetime.now(timezone.utc).isoformat()


def public_user(row):
    return {key: row[key] for key in ("id", "name", "email", "created_at")}


# Invitations are returned with the group, inviter, and invitee names joined in.
# The invitee is not a member yet, so it has no other way to learn those names.
INVITATION_SELECT = """SELECT i.*, g.name AS group_name, inviter.name AS invited_by_name, invitee.name AS invited_user_name
    FROM invitations i
    LEFT JOIN groups g ON g.id=i.group_id
    LEFT JOIN users inviter ON inviter.id=i.invited_by
    LEFT JOIN users invitee ON invitee.id=i.invited_user_id"""


def invitation_with_names(db, invitation_id):
    """Return one invitation row as a dict with display names, or None if missing."""
    row = db.execute(INVITATION_SELECT + " WHERE i.id=?", (str(invitation_id),)).fetchone()
    return dict(row) if row else None


@router.post("/auth/register", response_model=AuthResponse)
def register(body: RegistrationRequest, db=Depends(get_db)):
    name, email = body.name.strip(), body.email.strip().lower()
    if not name or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not body.password.strip():
        raise HTTPException(400, "Valid name, email, and password required")
    user = dict(id=str(uuid4()), name=name, email=email, created_at=now())
    token = create_token(user["id"])
    try:
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user["id"], name, email, hash_password(body.password), user["created_at"]))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered")
    return dict(access_token=token, user=user)


@router.post("/auth/login", response_model=AuthResponse)
def login(body: LoginRequest, db=Depends(get_db)):
    row = db.execute("SELECT * FROM users WHERE email=?", (body.email.strip().lower(),)).fetchone()
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    return dict(access_token=create_token(row["id"]), user=public_user(row))


@router.get("/users/me", response_model=User)
def me(user=Depends(current_user)):
    return user


@router.get("/groups", response_model=list[Group])
def list_groups(user=Depends(current_user), db=Depends(get_db)):
    return [dict(row) for row in db.execute("SELECT g.* FROM groups g JOIN group_members m ON m.group_id=g.id WHERE m.user_id=? ORDER BY g.created_at,g.id", (user["id"],))]


@router.post("/groups", response_model=Group)
def create_group(body: GroupCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    if not body.name.strip():
        raise HTTPException(400, "Group name required")
    if not db.execute("SELECT 1 FROM festivals WHERE id=?", (str(body.festival_id),)).fetchone():
        raise HTTPException(404, "Festival not found")
    group = dict(id=str(uuid4()), name=body.name.strip(), festival_id=str(body.festival_id), creator_id=user["id"], created_at=now())
    db.execute("INSERT INTO groups VALUES (?,?,?,?,?)", tuple(group.values()))
    db.execute("INSERT INTO group_members VALUES (?,?,?)", (group["id"], user["id"], group["created_at"]))
    return group


@router.get("/groups/{group_id}", response_model=Group)
def get_group(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    return dict(db.execute("SELECT * FROM groups WHERE id=?", (str(group_id),)).fetchone())


@router.get("/groups/{group_id}/members", response_model=list[GroupMember])
def members(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    # Join users so each member carries a display name and email, not just an ID.
    rows = db.execute("""SELECT m.*, u.name, u.email FROM group_members m LEFT JOIN users u ON u.id=m.user_id
                         WHERE m.group_id=? ORDER BY m.joined_at,m.user_id""", (str(group_id),))
    return [dict(row) for row in rows]


@router.delete("/groups/{group_id}/members/{user_id}", response_model=None)
def remove_member(group_id: UUID, user_id: UUID, user=Depends(require_creator), db=Depends(get_db)):
    if str(user_id) == user["id"]:
        raise HTTPException(400, "Cannot remove group creator")
    if not db.execute("DELETE FROM group_members WHERE group_id=? AND user_id=?", (str(group_id), str(user_id))).rowcount:
        raise HTTPException(404, "Member not found")
    return None


@router.post("/groups/{group_id}/invitations", response_model=Invitation)
def invite(group_id: UUID, body: InvitationCreateRequest, user=Depends(require_creator), db=Depends(get_db)):
    # Acquire the write lock before checking duplicates (the shared schema has no unique invitation index).
    db.execute("BEGIN IMMEDIATE")
    # Emails are stored lowercased at registration, so normalize before matching.
    invitee = db.execute("SELECT id FROM users WHERE email=?", (body.email.strip().lower(),)).fetchone()
    if invitee is None:
        raise HTTPException(404, "No SetSync account uses that email. Ask your friend to sign up first.")
    target, group = invitee["id"], str(group_id)
    if db.execute("SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (group, target)).fetchone():
        raise HTTPException(409, "User is already a member")
    if db.execute("SELECT 1 FROM invitations WHERE group_id=? AND invited_user_id=? AND status='pending'", (group, target)).fetchone():
        raise HTTPException(409, "Invitation already pending")
    invitation = dict(id=str(uuid4()), group_id=group, invited_user_id=target, invited_by=user["id"], status="pending", created_at=now())
    db.execute("INSERT INTO invitations VALUES (?,?,?,?,?,?)", tuple(invitation.values()))
    return invitation_with_names(db, invitation["id"])


@router.get("/invitations", response_model=list[Invitation])
def invitations(user=Depends(current_user), db=Depends(get_db)):
    return [dict(row) for row in db.execute(INVITATION_SELECT + " WHERE i.invited_user_id=? ORDER BY i.created_at,i.id", (user["id"],))]


def respond(invitation_id, status, user, db):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM invitations WHERE id=?", (str(invitation_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Invitation not found")
    if row["invited_user_id"] != user["id"]:
        raise HTTPException(403, "Invitation recipient required")
    if row["status"] != "pending":
        raise HTTPException(409, "Invitation already resolved")
    if status == "accepted":
        if db.execute("SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (row["group_id"], user["id"])).fetchone():
            raise HTTPException(409, "User is already a member")
        db.execute("INSERT INTO group_members VALUES (?,?,?)", (row["group_id"], user["id"], now()))
    db.execute("UPDATE invitations SET status=? WHERE id=?", (status, str(invitation_id)))
    return invitation_with_names(db, invitation_id)


@router.post("/invitations/{invitation_id}/accept", response_model=Invitation)
def accept(invitation_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return respond(invitation_id, "accepted", user, db)


@router.post("/invitations/{invitation_id}/reject", response_model=Invitation)
def reject(invitation_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return respond(invitation_id, "rejected", user, db)
