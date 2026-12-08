"""Scheduling routes (Agent 4): group schedules, generated options, personal plans, meetups.

Permissions
- Any group member: list/get/create schedules, generate and list options, read and
  replace their own personal schedule, create/list meetups, respond to meetups.
- Schedule author or group creator: rename a schedule.
- Group creator only: activate/deactivate a schedule and apply an option.
- Meetup author or group creator: edit a meetup.

Items in the active schedule with user_id NULL belong to the whole group; items with a
user_id belong to that member (their part of a split plan, or their own overrides).
The engine lives in scheduling_engine.py and is re-exported here for Agent 5.
"""
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException

from .dependencies import get_db, require_creator, require_member
from .schemas import *
from .festival_maps import current_map_id, validate_marker
from .scheduling_engine import (  # noqa: F401  (re-exported for Agent 5)
    DEFAULT_WALK_MINUTES,
    ITEM_TYPES,
    clock,
    detect_conflicts,
    festival_zone,
    generate_options,
    generate_schedule_options,
    iso,
    load_scheduling_data,
    parse_time,
    score_schedule,
    store_options,
    suggest_replacements,
)

router = APIRouter(prefix="/api/v1", tags=["scheduling"], responses={501: {"model": APIError}})


# ---------------------------------------------------------------- helpers

def now():
    return datetime.now(timezone.utc).isoformat()


def load_group(db, group_id):
    row = db.execute("SELECT * FROM groups WHERE id=?", (str(group_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Group not found")
    return row


def is_group_creator(db, group_id, user_id):
    return db.execute("SELECT 1 FROM groups WHERE id=? AND creator_id=?", (str(group_id), str(user_id))).fetchone() is not None


def load_schedule(db, group_id, schedule_id):
    row = db.execute("SELECT * FROM schedules WHERE id=? AND group_id=?", (str(schedule_id), str(group_id))).fetchone()
    if row is None:
        raise HTTPException(404, "Schedule not found in this group")
    return row


def active_schedule(db, group_id):
    return db.execute("SELECT * FROM schedules WHERE group_id=? AND is_active=1 ORDER BY created_at LIMIT 1", (str(group_id),)).fetchone()


def activate(db, group_id, schedule_id):
    """Make this the group's only active schedule."""
    db.execute("UPDATE schedules SET is_active=0 WHERE group_id=? AND id<>?", (str(group_id), str(schedule_id)))
    db.execute("UPDATE schedules SET is_active=1 WHERE id=?", (str(schedule_id),))


def clean_text(value, field):
    value = (value or "").strip()
    if not value:
        raise HTTPException(422, f"{field} must not be blank")
    return value


def to_schedule(row):
    return Schedule.model_validate(dict(row))


def personal_items(db, schedule_id, user_id):
    """Read an authoritative snapshot, or preserve the legacy inheritance rules."""
    rows = [dict(r) for r in db.execute(
        """SELECT * FROM schedule_items WHERE schedule_id=? AND (user_id=? OR (
               user_id IS NULL AND NOT EXISTS (
                   SELECT 1 FROM personal_schedule_snapshots WHERE schedule_id=? AND user_id=?
               )
           ))""", (schedule_id, str(user_id), schedule_id, str(user_id)))]
    for row in rows:
        row["_start"], row["_end"] = parse_time(row["start_time"]), parse_time(row["end_time"])
    mine = [r for r in rows if r["user_id"] is not None]
    visible = mine + [r for r in rows if r["user_id"] is None
                      and not any(r["_start"] < m["_end"] and m["_start"] < r["_end"] for m in mine)]
    visible.sort(key=lambda r: (r["_start"], r["_end"], r["id"]))
    return [ScheduleItem.model_validate({k: v for k, v in r.items() if not k.startswith("_")}) for r in visible]


# ---------------------------------------------------------------- schedules

@router.post("/groups/{group_id}/schedules", response_model=Schedule)
def create_schedule(group_id: UUID, body: ScheduleCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    load_group(db, group_id)
    schedule_id = str(uuid4())
    db.execute("INSERT INTO schedules (id, group_id, name, created_by, created_at, is_active) VALUES (?,?,?,?,?,0)",
               (schedule_id, str(group_id), clean_text(body.name, "name"), str(user["id"]), now()))
    return to_schedule(load_schedule(db, group_id, schedule_id))


@router.get("/groups/{group_id}/schedules", response_model=list[Schedule])
def list_schedules(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM schedules WHERE group_id=? ORDER BY created_at, rowid", (str(group_id),))
    return [to_schedule(r) for r in rows]


@router.get("/groups/{group_id}/schedules/{schedule_id}", response_model=Schedule)
def get_schedule(group_id: UUID, schedule_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    return to_schedule(load_schedule(db, group_id, schedule_id))


@router.patch("/groups/{group_id}/schedules/{schedule_id}", response_model=Schedule)
def update_schedule(group_id: UUID, schedule_id: UUID, body: ScheduleUpdateRequest, user=Depends(require_member), db=Depends(get_db)):
    row = load_schedule(db, group_id, schedule_id)
    creator = is_group_creator(db, group_id, user["id"])
    name = None
    if body.name is not None:
        if not (creator or row["created_by"] == str(user["id"])):
            raise HTTPException(403, "Only the schedule's author or the group creator can rename it")
        name = clean_text(body.name, "name")
    if body.is_active is not None and body.is_active != bool(row["is_active"]) and not creator:
        raise HTTPException(403, "Only the group creator can change the active schedule")
    if name is not None:
        db.execute("UPDATE schedules SET name=? WHERE id=?", (name, row["id"]))
    if body.is_active is True:
        activate(db, group_id, row["id"])
    elif body.is_active is False:
        db.execute("UPDATE schedules SET is_active=0 WHERE id=?", (row["id"],))
    return to_schedule(load_schedule(db, group_id, schedule_id))


# ---------------------------------------------------------------- options

@router.post("/groups/{group_id}/schedule-options/generate", response_model=ScheduleGenerationResponse)
def generate(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    load_group(db, group_id)
    options = generate_schedule_options(str(group_id), db=db)
    store_options(db, options)
    return ScheduleGenerationResponse(options=options)


@router.get("/groups/{group_id}/schedule-options", response_model=list[ScheduleOption])
def list_options(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM schedule_options WHERE group_id=? ORDER BY rowid", (str(group_id),))
    return [ScheduleOption.model_validate(dict(r)) for r in rows]


def option_rows(db, group, details, members):
    """Validate an option's items against current data and return rows to insert."""
    items = details.get("items") if isinstance(details, dict) else None
    if not isinstance(items, list):
        raise HTTPException(422, "Option has no items to apply")
    rows = []
    for item in items:
        try:
            kind = item["item_type"]
            start, end = parse_time(item["start_time"]), parse_time(item["end_time"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(422, "Option contains an invalid item; generate options again")
        owner = item.get("user_id")
        performance_id = item.get("performance_id")
        if kind not in ITEM_TYPES or end <= start:
            raise HTTPException(422, "Option contains an invalid item; generate options again")
        if owner is not None and str(owner) not in members:
            raise HTTPException(422, "Option refers to someone who is no longer in the group; generate options again")
        if kind == "performance":
            performance = db.execute("SELECT festival_id, group_id FROM performances WHERE id=?", (str(performance_id),)).fetchone()
            if performance is None or performance["festival_id"] != group["festival_id"] or performance["group_id"] not in (None, group["id"]):
                raise HTTPException(422, "Option refers to a set that no longer exists; generate options again")
        elif performance_id is not None:
            raise HTTPException(422, "Only performance items can reference a performance")
        rows.append((str(performance_id) if performance_id else None, str(owner) if owner else None, kind, iso(start), iso(end)))
    return rows


@router.post("/groups/{group_id}/schedule-options/{option_id}/apply", response_model=Schedule)
def apply_option(group_id: UUID, option_id: UUID, user=Depends(require_creator), db=Depends(get_db)):
    db.execute("BEGIN IMMEDIATE")
    group = load_group(db, group_id)
    option = db.execute("SELECT * FROM schedule_options WHERE id=? AND group_id=?", (str(option_id), str(group_id))).fetchone()
    if option is None:
        raise HTTPException(404, "Schedule option not found in this group")
    try:
        details = json.loads(option["details_json"])
    except ValueError:
        raise HTTPException(422, "Option details are not valid JSON")
    members = {r["user_id"] for r in db.execute("SELECT user_id FROM group_members WHERE group_id=?", (group["id"],))}
    rows = option_rows(db, group, details, members)

    target = None
    if option["schedule_id"]:
        target = db.execute("SELECT * FROM schedules WHERE id=? AND group_id=?", (option["schedule_id"], group["id"])).fetchone()
    if target is None:
        schedule_id = str(uuid4())
        name = (details.get("label") if isinstance(details, dict) else None) or option["option_type"] 
        db.execute("INSERT INTO schedules (id, group_id, name, created_by, created_at, is_active) VALUES (?,?,?,?,?,0)",
                   (schedule_id, group["id"], f"{name} plan", str(user["id"]), now()))
    else:
        schedule_id = target["id"]
        customized = {row["user_id"] for row in db.execute(
            "SELECT user_id FROM personal_schedule_snapshots WHERE schedule_id=?", (schedule_id,)
        )}
        db.execute("""DELETE FROM schedule_items WHERE schedule_id=? AND (
            user_id IS NULL OR user_id NOT IN (
                SELECT user_id FROM personal_schedule_snapshots WHERE schedule_id=?
            ))""", (schedule_id, schedule_id))
        rows = [row for row in rows if row[1] not in customized]
    db.executemany(
        "INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time) VALUES (?,?,?,?,?,?,?)",
        [(str(uuid4()), schedule_id, *row) for row in rows])
    db.execute("UPDATE schedule_options SET schedule_id=? WHERE id=?", (schedule_id, option["id"]))
    activate(db, group["id"], schedule_id) # turns all is_active for all schedules for the current group to 0 and the current one's to 1
    return to_schedule(load_schedule(db, group_id, schedule_id)) # returns the current schedule


# ---------------------------------------------------------------- personal schedule

@router.get("/groups/{group_id}/personal-schedule", response_model=list[ScheduleItem])
def get_personal_schedule(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    schedule = active_schedule(db, group_id)
    return [] if schedule is None else personal_items(db, schedule["id"], user["id"])


@router.get("/groups/{group_id}/personal-schedule/history", response_model=list[PersonalScheduleRevision])
def personal_schedule_history(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    return [
        PersonalScheduleRevision(
            id=row["id"], schedule_id=row["schedule_id"], user_id=row["user_id"],
            saved_at=row["saved_at"], changes=json.loads(row["changes_json"]),
        )
        for row in db.execute(
            """SELECT r.* FROM personal_schedule_revisions r
               JOIN schedules s ON s.id=r.schedule_id
               WHERE s.group_id=? AND r.user_id=?
               ORDER BY r.saved_at DESC, r.rowid DESC""",
            (str(group_id), str(user["id"])),
        )
    ]


def revision_item(db, item):
    metadata = db.execute(
        """SELECT a.name AS label, s.name AS stage FROM performances p
           JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id WHERE p.id=?""",
        (str(item.performance_id),),
    ).fetchone() if item.performance_id else None
    return RevisionItem(
        item_type=item.item_type, performance_id=item.performance_id,
        label=metadata["label"] if metadata else item.break_name or item.item_type.capitalize(),
        stage=metadata["stage"] if metadata else None, location=item.break_location,
        start_time=item.start_time, end_time=item.end_time,
    )


def revision_changes(db, previous, current, copied_ids):
    def key(item):
        return (item.item_type, item.performance_id, parse_time(item.start_time), parse_time(item.end_time),
                item.break_name, item.break_location)

    remaining = {item.id: item for item in current}
    removed = []
    # Match by content first so a regenerated ID or reordered submission is a no-op.
    for old in previous:
        match = next((item for item in remaining.values() if key(item) == key(old)), None)
        if match is None:
            removed.append(old)
        else:
            del remaining[match.id]

    changes = []
    for old in removed:
        new = remaining.pop(copied_ids.get(old.id, old.id), None)
        changes.append(RevisionChange(before=revision_item(db, old), after=revision_item(db, new) if new else None))
    changes.extend(RevisionChange(after=revision_item(db, new)) for new in remaining.values())
    return changes


@router.patch("/groups/{group_id}/personal-schedule", response_model=list[ScheduleItem])
def replace_personal_schedule(group_id: UUID, body: PersonalScheduleRequest, user=Depends(require_member), db=Depends(get_db)):
    """Atomically replace the caller's effective schedule and record its changes."""
    db.execute("BEGIN IMMEDIATE")
    group = load_group(db, group_id)
    schedule = active_schedule(db, group_id)
    if schedule is None:
        raise HTTPException(404, "This group has no active schedule yet")
    if body.schedule_id is not None and str(body.schedule_id) != schedule["id"]:
        raise HTTPException(422, "The active schedule changed. Reopen your plan and try again.")
    me = str(user["id"])
    previous = personal_items(db, schedule["id"], me)
    zone = festival_zone(db.execute("SELECT timezone FROM festivals WHERE id=?", (group["festival_id"],)).fetchone()["timezone"])
    seen, rows, checks = set(), [], []
    for item in body.items:
        item_id = str(item.id)
        if item_id in seen:
            raise HTTPException(422, f"Item {item_id} appears more than once")
        seen.add(item_id)
        if str(item.schedule_id) != schedule["id"]:
            raise HTTPException(422, f"Item {item_id} must belong to the group's active schedule {schedule['id']}")
        if item.user_id is not None and str(item.user_id) != me:
            raise HTTPException(403, "You can only edit your own schedule items")
        if item.item_type not in ITEM_TYPES:
            raise HTTPException(422, f"item_type must be one of {', '.join(ITEM_TYPES)}")
        start, end = parse_time(item.start_time), parse_time(item.end_time)
        if end <= start:
            raise HTTPException(422, f"Item {item_id} must end after it starts")
        existing = db.execute("SELECT schedule_id, user_id FROM schedule_items WHERE id=?", (item_id,)).fetchone()
        if existing is not None and (existing["schedule_id"] != schedule["id"] or existing["user_id"] != me):
            raise HTTPException(422, f"Item id {item_id} belongs to the group plan or another member; use a new id")
        break_name = (item.break_name or "").strip() or None
        break_location = (item.break_location or "").strip() or None
        if (break_name or break_location) and item.item_type != "break":
            raise HTTPException(422, "Only breaks can have a break name or location")
        if len(break_name or "") > 120 or len(break_location or "") > 240:
            raise HTTPException(422, "Use up to 120 characters for the break name and 240 for the location")
        label = f"{break_name or item.item_type} {clock(start, zone)}-{clock(end, zone)}"
        if item.item_type == "performance":
            if item.performance_id is None:
                raise HTTPException(422, f"Performance item {item_id} needs a performance_id")
            performance = db.execute(
                "SELECT p.festival_id, p.group_id, p.start_time, p.end_time, a.name FROM performances p JOIN artists a ON a.id=p.artist_id WHERE p.id=?",
                (str(item.performance_id),)).fetchone()
            if performance is None or performance["festival_id"] != group["festival_id"] or performance["group_id"] not in (None, group["id"]):
                raise HTTPException(422, f"Performance {item.performance_id} is not part of this group's festival")
            if start < parse_time(performance["start_time"]) or end > parse_time(performance["end_time"]):
                raise HTTPException(422, f"Item {item_id} must fall within the {performance['name']} set")
            label = f"{performance['name']} {clock(start, zone)}-{clock(end, zone)}"
        elif item.performance_id is not None:
            raise HTTPException(422, "Only performance items can reference a performance")
        rows.append((item_id, schedule["id"], str(item.performance_id) if item.performance_id else None, me, item.item_type, iso(start), iso(end), break_name, break_location))
        checks.append({"id": item_id, "label": label, "start_time": start, "end_time": end})
    conflicts = detect_conflicts(checks, walking_minutes=0)
    if conflicts:
        raise HTTPException(422, "Schedule conflict: " + "; ".join(c["message"] for c in conflicts))
    copied = body.copied_item_ids
    inherited_ids = {item.id for item in previous if item.user_id is None}
    if (not all(str(item_id) in seen for item_id in copied.values())
            or len(set(copied.values())) != len(copied)):
        raise HTTPException(422, "Invalid copied schedule item IDs")
    copies = {old: new for old, new in copied.items() if old in inherited_ids}
    submitted = {item.id: item for item in body.items}
    for old in previous:
        replacement = submitted.get(copies.get(old.id, old.id))
        if replacement is None or (old.item_type, old.performance_id) == (replacement.item_type, replacement.performance_id):
            continue
        if "performance" in (old.item_type, replacement.item_type) and not (
            parse_time(old.start_time) < parse_time(replacement.end_time)
            and parse_time(replacement.start_time) < parse_time(old.end_time)
        ):
            raise HTTPException(422, "A replacement involving a performance must overlap the original event.")
    db.execute("INSERT OR IGNORE INTO personal_schedule_snapshots VALUES (?,?)", (schedule["id"], me))
    db.execute("DELETE FROM schedule_items WHERE schedule_id=? AND user_id=?", (schedule["id"], me))
    db.executemany(
        """INSERT INTO schedule_items
           (id, schedule_id, performance_id, user_id, item_type, start_time, end_time, break_name, break_location)
           VALUES (?,?,?,?,?,?,?,?,?)""", rows,
    )
    current = personal_items(db, schedule["id"], me)
    changes = revision_changes(db, previous, current, copies)
    if changes:
        db.execute(
            "INSERT INTO personal_schedule_revisions VALUES (?,?,?,?,?)",
            (str(uuid4()), schedule["id"], me, now(),
             json.dumps([change.model_dump(mode="json") for change in changes])),
        )
    return current


# ---------------------------------------------------------------- meetups

def load_meetup(db, group_id, meetup_id):
    row = db.execute("SELECT * FROM meetups WHERE id=? AND group_id=?", (str(meetup_id), str(group_id))).fetchone()
    if row is None:
        raise HTTPException(404, "Meetup not found in this group")
    return row


@router.post("/groups/{group_id}/meetups", response_model=Meetup)
def create_meetup(group_id: UUID, body: MeetupCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    load_group(db, group_id)
    db.execute("BEGIN IMMEDIATE")
    marker = validate_marker(db, group_id, body.marker)
    meetup_id = str(uuid4())
    title = clean_text(body.title, "title") if body.title is not None else None
    db.execute(
        """INSERT INTO meetups (id, group_id, location, meetup_time, created_by, marker, title, status)
           VALUES (?,?,?,?,?,?,?, 'planned')""",
        (meetup_id, str(group_id), clean_text(body.location, "location"), iso(body.meetup_time),
         str(user["id"]), marker, title),
    )
    return Meetup.model_validate(dict(load_meetup(db, group_id, meetup_id)))


@router.get("/groups/{group_id}/meetups", response_model=list[Meetup])
def list_meetups(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = [dict(r) for r in db.execute("SELECT * FROM meetups WHERE group_id=?", (str(group_id),))]
    rows.sort(key=lambda r: (parse_time(r["meetup_time"]), r["id"]))
    return [Meetup.model_validate(r) for r in rows]


@router.patch("/groups/{group_id}/meetups/{meetup_id}", response_model=Meetup)
def update_meetup(group_id: UUID, meetup_id: UUID, body: MeetupUpdateRequest, user=Depends(require_member), db=Depends(get_db)):
    db.execute('BEGIN IMMEDIATE')
    row = load_meetup(db, group_id, meetup_id)
    if row["created_by"] != str(user["id"]) and not is_group_creator(db, group_id, user["id"]):
        raise HTTPException(403, "Only the meetup's author or the group creator can edit it")
    pending = db.execute("SELECT 1 FROM meetup_change_proposals WHERE meetup_id=? AND status='pending'", (row['id'],)).fetchone()
    if pending and (body.location is not None or body.meetup_time is not None):
        raise HTTPException(409, "Resolve the pending proposal before directly editing this meetup")
    if body.status is not None and body.status != 'planned':
        db.execute("UPDATE meetup_change_proposals SET status='superseded', resolved_at=? WHERE meetup_id=? AND status='pending'", (now(), row['id']))
    location = clean_text(body.location, "location") if body.location is not None else None
    if location is not None:
        db.execute("UPDATE meetups SET location=? WHERE id=?", (location, row["id"]))
    if body.meetup_time is not None:
        db.execute("UPDATE meetups SET meetup_time=? WHERE id=?", (iso(body.meetup_time), row["id"]))
    if body.status is not None:
        db.execute("UPDATE meetups SET status=? WHERE id=?", (body.status, row["id"]))
    return Meetup.model_validate(dict(load_meetup(db, group_id, meetup_id)))


@router.post("/groups/{group_id}/meetups/{meetup_id}/respond", response_model=MeetupResponse)
def respond_to_meetup(group_id: UUID, meetup_id: UUID, body: MeetupResponseRequest, user=Depends(require_member), db=Depends(get_db)):
    row = load_meetup(db, group_id, meetup_id)
    if row["status"] == "cancelled":
        raise HTTPException(422, "This meetup was cancelled")
    db.execute("INSERT INTO meetup_responses (meetup_id, user_id, response) VALUES (?,?,?) "
               "ON CONFLICT(meetup_id, user_id) DO UPDATE SET response=excluded.response", (row["id"], str(user["id"]), body.response))
    return MeetupResponse(meetup_id=row["id"], user_id=str(user["id"]), response=body.response)

# ---------------------------------------------------- meetup change proposals

def proposal_view(db, group_id, proposal_id):
    row = db.execute("""SELECT p.*, m.group_id, u.name AS proposed_by_name
        FROM meetup_change_proposals p JOIN meetups m ON m.id=p.meetup_id
        JOIN users u ON u.id=p.proposed_by WHERE p.id=? AND m.group_id=?""",
        (str(proposal_id), str(group_id))).fetchone()
    if row is None:
        raise HTTPException(404, "Meetup proposal not found in this group")
    result = dict(row)
    meetup = load_meetup(db, group_id, row['meetup_id'])
    result['is_current'] = row['status'] == 'pending' and proposal_is_current(db, row, meetup)
    result['votes'] = [dict(v) for v in db.execute("""SELECT v.user_id, u.name AS user_name,
        v.response, v.note, v.responded_at FROM meetup_proposal_votes v
        JOIN users u ON u.id=v.user_id WHERE v.proposal_id=? ORDER BY v.user_id""", (row['id'],))]
    return MeetupChangeProposal.model_validate(result)


def proposal_is_current(db, proposal, meetup):
    electorate = {r['user_id'] for r in db.execute('SELECT user_id FROM meetup_proposal_votes WHERE proposal_id=?', (proposal['id'],))}
    members = {r['user_id'] for r in db.execute('SELECT user_id FROM group_members WHERE group_id=?', (meetup['group_id'],))}
    original_marker = decode_marker(proposal['original_marker'])
    proposed_marker = decode_marker(proposal['proposed_marker'])
    if proposed_marker is not None and proposed_marker != original_marker:
        if str(proposed_marker.map_id) != current_map_id(db, meetup['group_id']):
            return False
    return (
        original_marker == decode_marker(meetup['marker'])
        and meetup['status'] == 'planned'
        and proposal['original_location'] == meetup['location']
        and parse_time(proposal['original_meetup_time']) == parse_time(meetup['meetup_time'])
        and electorate == members
    )


def apply_approved_proposal(db, proposal):
    db.execute('UPDATE meetups SET location=?, meetup_time=?, marker=? WHERE id=?',
               (proposal['proposed_location'], proposal['proposed_meetup_time'], proposal['proposed_marker'], proposal['meetup_id']))
    # Attendance confirmations refer to the old time/place, and need reconfirmation.
    db.execute('DELETE FROM meetup_responses WHERE meetup_id=?', (proposal['meetup_id'],))
    db.execute("UPDATE meetup_change_proposals SET status='accepted', resolved_at=? WHERE id=?", (now(), proposal['id']))


@router.get('/groups/{group_id}/meetup-proposals', response_model=list[MeetupChangeProposal])
def list_meetup_proposals(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    ids = [r['id'] for r in db.execute('''SELECT p.id FROM meetup_change_proposals p
        JOIN meetups m ON m.id=p.meetup_id WHERE m.group_id=? ORDER BY p.created_at, p.rowid''', (str(group_id),))]
    return [proposal_view(db, group_id, proposal_id) for proposal_id in ids]


@router.post('/groups/{group_id}/meetups/{meetup_id}/proposals', response_model=MeetupChangeProposal)
def propose_meetup_change(group_id: UUID, meetup_id: UUID, body: MeetupProposalCreateRequest,
                          user=Depends(require_member), db=Depends(get_db)):
    db.execute('BEGIN IMMEDIATE')
    meetup = load_meetup(db, group_id, meetup_id)
    if meetup['status'] != 'planned':
        raise HTTPException(409, 'Only planned meetups can receive proposals')
    location = clean_text(body.location, 'location') if body.location is not None else meetup['location']
    time = iso(body.meetup_time) if body.meetup_time is not None else meetup['meetup_time']
    marker = validate_marker(db, group_id, body.marker) if "marker" in body.model_fields_set else meetup['marker']
    if (location == meetup['location'] and parse_time(time) == parse_time(meetup['meetup_time'])
            and decode_marker(marker) == decode_marker(meetup['marker'])):
        raise HTTPException(422, 'Propose a different time, location, or map pin')
    pending = db.execute("SELECT * FROM meetup_change_proposals WHERE meetup_id=? AND status='pending'", (str(meetup_id),)).fetchone()
    if pending:
        if proposal_is_current(db, pending, meetup):
            raise HTTPException(409, 'This meetup already has a pending proposal')
        db.execute("UPDATE meetup_change_proposals SET status='superseded', resolved_at=? WHERE id=?", (now(), pending['id']))
    proposal_id, created = str(uuid4()), now()
    db.execute('''INSERT INTO meetup_change_proposals
        (id,meetup_id,proposed_by,original_location,original_meetup_time,proposed_location,proposed_meetup_time,original_marker,proposed_marker,status,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,'pending',?)''',
        (proposal_id, str(meetup_id), str(user['id']), meetup['location'], meetup['meetup_time'], location, time, meetup['marker'], marker, created))
    electorate = [r['user_id'] for r in db.execute('SELECT user_id FROM group_members WHERE group_id=?', (str(group_id),))]
    db.executemany('INSERT INTO meetup_proposal_votes VALUES (?,?,?,?,?)',
        [(proposal_id, member, 'accepted' if member == str(user['id']) else 'pending', None,
          created if member == str(user['id']) else None) for member in electorate])
    if len(electorate) == 1:
        apply_approved_proposal(db, db.execute('SELECT * FROM meetup_change_proposals WHERE id=?', (proposal_id,)).fetchone())
    return proposal_view(db, group_id, proposal_id)


@router.post('/groups/{group_id}/meetup-proposals/{proposal_id}/respond', response_model=MeetupChangeProposal)
def respond_to_meetup_proposal(group_id: UUID, proposal_id: UUID, body: MeetupProposalResponseRequest,
                              user=Depends(require_member), db=Depends(get_db)):
    db.execute('BEGIN IMMEDIATE')
    view = proposal_view(db, group_id, proposal_id)  # Group isolation before any write.
    proposal = db.execute('SELECT * FROM meetup_change_proposals WHERE id=?', (str(proposal_id),)).fetchone()
    vote = db.execute('SELECT * FROM meetup_proposal_votes WHERE proposal_id=? AND user_id=?', (str(proposal_id), str(user['id']))).fetchone()
    if vote is None:
        raise HTTPException(403, 'You were not a member when this proposal was created')
    if proposal['status'] != 'pending':
        if proposal['status'] in ('accepted', 'rejected') and vote['response'] == body.response:
            return view  # Network retries cannot apply/reject a proposal twice.
        raise HTTPException(409, 'This proposal has already been resolved')
    meetup = load_meetup(db, group_id, proposal['meetup_id'])
    if not proposal_is_current(db, proposal, meetup):
        raise HTTPException(409, 'Meetup, group membership, or festival map changed. Create a new proposal.')
    if vote['response'] != 'pending':
        if vote['response'] == body.response:
            return view
        raise HTTPException(409, 'Your proposal vote has already been submitted')
    db.execute('UPDATE meetup_proposal_votes SET response=?, note=?, responded_at=? WHERE proposal_id=? AND user_id=?',
               (body.response, body.note, now(), str(proposal_id), str(user['id'])))
    if body.response == 'rejected':
        db.execute("UPDATE meetup_change_proposals SET status='rejected', resolved_at=? WHERE id=?", (now(), str(proposal_id)))
    elif not db.execute("SELECT 1 FROM meetup_proposal_votes WHERE proposal_id=? AND response!='accepted'", (str(proposal_id),)).fetchone():
        apply_approved_proposal(db, proposal)
    return proposal_view(db, group_id, proposal_id)
