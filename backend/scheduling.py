"""Scheduling routes (Agent 4): group schedules, generated options, personal plans, meetups.

Permissions
- Any group member: list/get/create schedules, generate and list options, read and
  replace their own personal schedule, create/list meetups, respond to meetups.
- Schedule author or group creator: rename a schedule.
- Any group member: read shared schedule history.
- Group creator only: edit the shared agenda, activate/deactivate a schedule, and apply an option.
- Meetup author or group creator: edit a meetup.

A row with is_personal=0 belongs to the shared agenda. Its optional user_id records
an optimizer split assignment. A row with is_personal=1 belongs to its user alone.
The engine lives in scheduling_engine.py and is re-exported here for Agent 5.
"""
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException

from .dependencies import get_db, require_creator, require_member
from .schemas import *
from .festival_maps import current_map_id, validate_marker
from .ai import refine
from .scheduling_engine import (  # noqa: F401  (re-exported for Agent 5)
    DEFAULT_WALK_MINUTES,
    ITEM_TYPES,
    build_context,
    clock,
    find_gap,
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
    db.execute(
        "UPDATE schedules SET is_active=0, revision=revision+1 WHERE group_id=? AND id<>? AND is_active=1",
        (str(group_id), str(schedule_id)),
    )
    db.execute("UPDATE schedules SET is_active=1 WHERE id=?", (str(schedule_id),))


def clean_text(value, field):
    value = (value or "").strip()
    if not value:
        raise HTTPException(422, f"{field} must not be blank")
    return value


def to_schedule(row, items=None, attendance=None):
    return Schedule.model_validate({**dict(row), "items": items, "attendance": attendance})


def to_schedule_item(row):
    fields = dict(row)
    fields["is_inherited"] = not fields.pop("is_personal")
    return ScheduleItem.model_validate(fields)


def group_items(db, schedule_id):
    items = [to_schedule_item(row) for row in db.execute(
        "SELECT * FROM schedule_items WHERE schedule_id=? AND is_personal=0", (schedule_id,)
    )]
    return sorted(items, key=lambda item: (parse_time(item.start_time), parse_time(item.end_time), item.id))


def personal_items(db, schedule_id, user_id):
    """Read an authoritative snapshot, or preserve the legacy inheritance rules."""
    customized = db.execute(
        "SELECT 1 FROM personal_schedule_snapshots WHERE schedule_id=? AND user_id=?",
        (schedule_id, str(user_id)),
    ).fetchone()
    items = [to_schedule_item(row) for row in db.execute(
        """SELECT * FROM schedule_items WHERE schedule_id=? AND (
               (user_id=? AND is_personal=1) OR (
                   ?=0 AND is_personal=0 AND (user_id IS NULL OR user_id=?)
               )
           )""", (schedule_id, str(user_id), int(customized is not None), str(user_id)),
    )]
    owned = [item for item in items if item.user_id is not None]
    visible = owned + [item for item in items if item.user_id is None and not any(
        parse_time(item.start_time) < parse_time(other.end_time) and
        parse_time(other.start_time) < parse_time(item.end_time) for other in owned
    )]
    return sorted(visible, key=lambda item: (parse_time(item.start_time), parse_time(item.end_time), item.id))


def attendance_key(item):
    """Sets match on the performance; free-text breaks on their exact contents and times."""
    if item.item_type == "performance":
        return ("performance", item.performance_id)
    return ("break", item.break_name, item.break_location, parse_time(item.start_time), parse_time(item.end_time))


def group_attendance(db, group_id, schedule_id):
    """The shared agenda as members' effective personal plans leave it.

    One entry per set or break that at least one member still attends, with the attendees
    in membership order. Entries nobody attends are omitted; entries only in personal plans
    are included. An entry keeps its shared row's ID (is_inherited=True) when the shared
    agenda has one, so the organizer's editor can still open it. Read-only: the agenda
    editor keeps working on `Schedule.items`.
    """
    members = [row["user_id"] for row in db.execute(
        "SELECT user_id FROM group_members WHERE group_id=? ORDER BY joined_at, rowid", (str(group_id),)
    )]
    shared = {}
    for item in group_items(db, schedule_id):
        if item.item_type in ("performance", "break"):
            shared.setdefault(attendance_key(item), item)
    entries = {}
    for member in members:
        for item in personal_items(db, schedule_id, member):
            if item.item_type not in ("performance", "break"):
                continue
            key = attendance_key(item)
            start, end = parse_time(item.start_time), parse_time(item.end_time)
            entry = entries.get(key)
            if entry is None:
                base = shared.get(key, item)
                entries[key] = entry = {"item": base, "shared": key in shared, "start": start, "end": end, "attendees": []}
            entry["start"], entry["end"] = min(entry["start"], start), max(entry["end"], end)
            if member not in entry["attendees"]:
                entry["attendees"].append(member)
    result = [
        entry["item"].model_copy(update={
            "user_id": None, "is_inherited": entry["shared"], "attendee_ids": [UUID(m) for m in entry["attendees"]],
            "start_time": entry["start"], "end_time": entry["end"],
        })
        for entry in entries.values()
    ]
    return sorted(result, key=lambda item: (parse_time(item.start_time), parse_time(item.end_time), str(item.id)))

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
    db.execute("BEGIN")
    row = load_schedule(db, group_id, schedule_id)
    return to_schedule(row, group_items(db, row["id"]), group_attendance(db, group_id, row["id"]))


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
        db.execute("UPDATE schedules SET is_active=0, revision=revision+1 WHERE id=? AND is_active=1", (row["id"],))
    return to_schedule(load_schedule(db, group_id, schedule_id))


# ---------------------------------------------------------------- options

@router.post("/groups/{group_id}/schedule-options/generate", response_model=ScheduleGenerationResponse)
def generate(group_id: UUID, walking_minutes: int = DEFAULT_WALK_MINUTES, user=Depends(require_member), db=Depends(get_db)):
    load_group(db, group_id)
    options = generate_schedule_options(str(group_id), db=db, walking_minutes=walking_minutes)
    options = refine(db, group_id, user["id"], [], options, walking_minutes)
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
        db.execute("DELETE FROM schedule_items WHERE schedule_id=? AND is_personal=0", (schedule_id,))
        db.execute("UPDATE schedules SET revision=revision+1 WHERE id=?", (schedule_id,))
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
        stage=metadata["stage"] if metadata else None, location=item.break_location, marker=item.marker,
        start_time=item.start_time, end_time=item.end_time,
    )


def revision_changes(db, previous, current, copied_ids, match_owner=False):
    remaining = {item.id: item for item in current}
    removed = []
    # Match by content first so a regenerated ID or reordered submission is a no-op.
    for old in previous:
        match = next((item for item in remaining.values() if item_contents(item) == item_contents(old) and (not match_owner or item.user_id == old.user_id)), None)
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


def item_contents(item):
    return (
        item.item_type, item.performance_id, parse_time(item.start_time), parse_time(item.end_time),
        item.break_name, item.break_location, item.marker,
    )


def item_row(item):
    return (
        str(item.id), str(item.schedule_id), str(item.performance_id) if item.performance_id else None,
        str(item.user_id) if item.user_id else None, item.item_type,
        iso(item.start_time), iso(item.end_time), item.break_name, item.break_location,
        item.marker.model_dump_json() if item.marker else None,
    )


def validated_item(db, group, schedule_id, item, zone, owner, previous):
    """Validate an agenda draft row and return its normalized item and timing input."""
    if item.item_type not in ITEM_TYPES:
        raise HTTPException(422, f"item_type must be one of {', '.join(ITEM_TYPES)}")
    start, end = parse_time(item.start_time), parse_time(item.end_time)
    if end <= start:
        raise HTTPException(422, f"Item {item.id} must end after it starts")
    name = (item.break_name or "").strip() or None
    location = (item.break_location or "").strip() or None
    if (name or location or item.marker) and item.item_type != "break":
        raise HTTPException(422, "Only breaks can have a break name, location or marker")
    if len(name or "") > 120 or len(location or "") > 240:
        raise HTTPException(422, "Use up to 120 characters for the break name and 240 for the location")
    if item.marker is not None and (previous is None or previous.marker != item.marker):
        validate_marker(db, group["id"], item.marker)

    label = name or item.item_type
    stage_id, stage_name = None, None
    if item.item_type == "performance":
        if item.performance_id is None:
            raise HTTPException(422, f"Performance item {item.id} needs a performance_id")
        performance = db.execute(
            """SELECT p.festival_id, p.group_id, p.start_time, p.end_time, a.name, p.stage_id, s.name AS stage
               FROM performances p JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id
               WHERE p.id=?""", (str(item.performance_id),),
        ).fetchone()
        if performance is None or performance["festival_id"] != group["festival_id"] or performance["group_id"] not in (None, group["id"]):
            raise HTTPException(422, f"Performance {item.performance_id} is not part of this group's festival")
        if start < parse_time(performance["start_time"]) or end > parse_time(performance["end_time"]):
            raise HTTPException(422, f"Item {item.id} must fall within the {performance['name']} set")
        label, stage_id, stage_name = performance["name"], performance["stage_id"], performance["stage"]
    elif item.performance_id is not None:
        raise HTTPException(422, "Only performance items can reference a performance")
    normalized = ScheduleItem(
        id=item.id, schedule_id=schedule_id, performance_id=item.performance_id, user_id=owner,
        item_type=item.item_type, start_time=start, end_time=end,
        break_name=name, break_location=location, marker=item.marker,
    )
    return normalized, {
        "id": item.id, "item_type": item.item_type, "performance_id": item.performance_id,
        "stage_id": stage_id, "stage_name": stage_name,
        "label": f"{label} {clock(start, zone)}-{clock(end, zone)}", "start_time": start, "end_time": end,
    }


def validate_replacement(previous, replacement):
    if (previous.item_type, previous.performance_id) == (replacement.item_type, replacement.performance_id):
        return
    if "performance" in (previous.item_type, replacement.item_type) and not (
        parse_time(previous.start_time) < parse_time(replacement.end_time)
        and parse_time(replacement.start_time) < parse_time(previous.end_time)
    ):
        raise HTTPException(422, "A replacement involving a performance must overlap the original event.")


def validate_split_edits(previous, proposed):
    """Edit generated split entries as a cohort, retaining all original assignees."""
    cohorts = {}
    for old in previous.values():
        if old.user_id is not None:
            key = ("performance", old.performance_id) if old.performance_id else item_contents(old)[:-1]
            cohorts.setdefault(key, []).append(old)
    for rows in cohorts.values():
        previous_contents = [item_contents(old) for old in rows]
        proposed_contents = [item_contents(proposed[old.id]) if old.id in proposed else None for old in rows]
        if proposed_contents != previous_contents and any(content != proposed_contents[0] for content in proposed_contents[1:]):
            raise HTTPException(422, "Apply changes to the entire split plan entry together.")


def group_timing_checks(db, group_id, schedule_id, previous, proposed, walking_minutes, allow_walking):
    """Validate inherited paths independently, grandfathering existing timing issues."""
    data = load_scheduling_data(db, group_id)
    ctx = build_context(data)
    walking_minutes = max(ctx.walk_minutes, walking_minutes or 0)
    customized = {row["user_id"] for row in db.execute(
        "SELECT user_id FROM personal_schedule_snapshots WHERE schedule_id=?", (schedule_id,)
    )}
    members = [member for member in ctx.members if member.user_id not in customized]
    for member in members or (None,):
        member_id = member.user_id if member else None
        before = [entry for item, entry in previous if item.user_id is None or str(item.user_id) == member_id]
        after = [entry for item, entry in proposed if item.user_id is None or str(item.user_id) == member_id]
        prior_conflicts = {(issue["type"], frozenset(issue["items"])): issue["minutes"]
                           for issue in detect_conflicts(before, walking_minutes=walking_minutes)}
        for issue in detect_conflicts(after, walking_minutes=walking_minutes):
            key = (issue["type"], frozenset(issue["items"]))
            if key in prior_conflicts and issue["minutes"] <= prior_conflicts[key]:
                continue
            if issue["type"] == "overlap":
                raise HTTPException(422, "Schedule conflict: " + issue["message"])
            if not allow_walking:
                raise HTTPException(422, "Walking time warning: " + issue["message"])
        if member is None:
            continue
        def hard_timing(entries):
            result = set()
            staged = sorted((entry for entry in entries if entry.get("stage_id")), key=lambda e: e["start_time"])
            busy = [(entry["start_time"], entry["end_time"]) for entry in staged]
            busy.extend((start, end) for start, end, _ in member.meetups)
            rules = [rule for rule in ctx.applied if rule["user_id"] in (None, member_id)]
            for entry in entries:
                start, end = entry["start_time"], entry["end_time"]
                if any(start < meetup_end and meetup_start < end for meetup_start, meetup_end, _ in member.meetups):
                    result.add(("scheduled meetup", entry["id"]))
                slot = ctx.by_id.get(str(entry["performance_id"]))
                if slot is None:
                    continue
                for rule in rules:
                    params = rule["parameters"]
                    if rule["type"] == "excluded_artist" and str(params["artist_id"]) == slot.artist_id:
                        result.add(("excluded artist constraint", entry["id"], slot.artist_id))
                    if rule["type"] == "time_window" and (
                        (params.get("start") and start < parse_time(params["start"])) or
                        (params.get("end") and end > parse_time(params["end"]))
                    ):
                        result.add(("attendance time window", entry["id"]))
            for first, second in zip(staged, staged[1:]):
                if first["stage_id"] == second["stage_id"]:
                    continue
                if member.max_walk is not None and ctx.walk_minutes > member.max_walk:
                    result.add(("walking limit", first["id"], second["id"]))
                busy.append((first["end_time"], first["end_time"] + timedelta(minutes=ctx.walk_minutes)))
            for index, rule in enumerate(member.breaks):
                start = find_gap(sorted(busy), rule)
                if start is None:
                    result.add(("required break", index))
                else:
                    busy.append((start, start + timedelta(minutes=rule.minutes)))
            return result

        violations = hard_timing(after) - hard_timing(before)
        if violations:
            reason = sorted(violation[0] for violation in violations)[0]
            raise HTTPException(422, f"Schedule constraint: the edit would violate a {reason}.")


def timing_entry(item, db):
    """Read timing metadata for an unchanged or legacy row without revalidating it."""
    performance = db.execute(
        """SELECT p.stage_id, s.name AS stage, a.name AS artist FROM performances p
           JOIN stages s ON s.id=p.stage_id JOIN artists a ON a.id=p.artist_id WHERE p.id=?""",
        (str(item.performance_id),),
    ).fetchone() if item.performance_id else None
    return {
        "id": item.id, "item_type": item.item_type, "performance_id": item.performance_id,
        "start_time": parse_time(item.start_time), "end_time": parse_time(item.end_time),
        "label": performance["artist"] if performance else item.break_name or item.item_type,
        "stage_id": performance["stage_id"] if performance else None,
        "stage_name": performance["stage"] if performance else None,
    }


@router.patch("/groups/{group_id}/schedules/{schedule_id}/agenda", response_model=Schedule)
def replace_group_agenda(
    group_id: UUID, schedule_id: UUID, body: GroupAgendaRequest,
    user=Depends(require_creator), db=Depends(get_db),
):
    db.execute("BEGIN IMMEDIATE")
    group = load_group(db, group_id)
    schedule = load_schedule(db, group_id, schedule_id)
    sid = schedule["id"]
    if not schedule["is_active"] or body.expected_revision != schedule["revision"]:
        raise HTTPException(409, "The group plan changed. Reload it and review your changes.")
    previous_items = group_items(db, sid)
    previous = {item.id: item for item in previous_items if item.item_type != "meetup"}
    zone = festival_zone(db.execute("SELECT timezone FROM festivals WHERE id=?", (group["festival_id"],)).fetchone()["timezone"])
    proposed, checks = {}, []
    for draft in body.items:
        if draft.id in proposed:
            raise HTTPException(422, f"Item {draft.id} appears more than once")
        old = previous.get(draft.id)
        if old is None and db.execute("SELECT 1 FROM schedule_items WHERE id=?", (str(draft.id),)).fetchone():
            raise HTTPException(422, "The item ID is already in use. Reopen the editor and try again.")
        if old is not None and item_contents(old) == item_contents(draft):
            item, check = old, timing_entry(old, db)
        else:
            item, check = validated_item(db, group, sid, draft, zone, old.user_id if old else None, old)
        if old is not None:
            validate_replacement(old, item)
        proposed[item.id] = item
        checks.append((item, check))

    validate_split_edits(previous, proposed)
    changes = revision_changes(db, previous.values(), proposed.values(), {}, match_owner=True)
    if not changes:
        return to_schedule(schedule, previous_items, group_attendance(db, group_id, sid))
    before_checks = [(item, timing_entry(item, db)) for item in previous.values()]
    group_timing_checks(db, group["id"], sid, before_checks, checks, body.walking_minutes, body.allow_walking_conflicts)

    deleted = previous.keys() - proposed.keys()
    db.executemany("DELETE FROM schedule_items WHERE schedule_id=? AND is_personal=0 AND id=?",
                   [(sid, str(item_id)) for item_id in deleted])
    db.executemany(
        """INSERT INTO schedule_items
           (id, schedule_id, performance_id, user_id, item_type, start_time, end_time, break_name, break_location, marker)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET performance_id=excluded.performance_id, item_type=excluded.item_type,
               start_time=excluded.start_time, end_time=excluded.end_time, break_name=excluded.break_name,
               break_location=excluded.break_location, marker=excluded.marker""",
        [item_row(item) for item in proposed.values()
         if item.id not in previous or item_contents(item) != item_contents(previous[item.id])],
    )
    db.execute("UPDATE schedules SET revision=revision+1 WHERE id=?", (sid,))
    db.execute("INSERT INTO group_schedule_revisions VALUES (?,?,?,?,?)", (
        str(uuid4()), sid, str(user["id"]), now(),
        json.dumps([change.model_dump(mode="json") for change in changes]),
    ))
    return to_schedule(load_schedule(db, group_id, schedule_id), group_items(db, sid), group_attendance(db, group_id, sid))


@router.get("/groups/{group_id}/schedules/{schedule_id}/history", response_model=list[GroupScheduleRevision])
def group_agenda_history(group_id: UUID, schedule_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    schedule = load_schedule(db, group_id, schedule_id)
    return [
        GroupScheduleRevision(
            id=row["id"], schedule_id=row["schedule_id"], user_id=row["user_id"], group_id=schedule["group_id"],
            saved_at=row["saved_at"], changes=json.loads(row["changes_json"]),
        )
        for row in db.execute(
            """SELECT * FROM group_schedule_revisions WHERE schedule_id=?
               ORDER BY saved_at DESC, rowid DESC""", (schedule["id"],),
        )
    ]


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
    prior = {item.id: item for item in previous}
    copied_from = {new: old for old, new in body.copied_item_ids.items() if old in prior and prior[old].is_inherited}
    for item in body.items:
        item_id = str(item.id)
        if item_id in seen:
            raise HTTPException(422, f"Item {item_id} appears more than once")
        seen.add(item_id)
        if str(item.schedule_id) != schedule["id"]:
            raise HTTPException(422, f"Item {item_id} must belong to the group's active schedule {schedule['id']}")
        if item.user_id is not None and str(item.user_id) != me:
            raise HTTPException(403, "You can only edit your own schedule items")
        existing = db.execute("SELECT schedule_id, user_id, is_personal FROM schedule_items WHERE id=?", (item_id,)).fetchone()
        if existing is not None and (existing["schedule_id"] != schedule["id"] or existing["user_id"] != me or not existing["is_personal"]):
            raise HTTPException(422, f"Item id {item_id} belongs to the group plan or another member; use a new id")
        old = prior.get(item.id) or prior.get(copied_from.get(item.id))
        normalized, check = validated_item(db, group, schedule["id"], item, zone, me, old)
        rows.append(item_row(normalized))
        checks.append(check)
    conflicts = detect_conflicts(checks, walking_minutes=0)
    if conflicts:
        raise HTTPException(422, "Schedule conflict: " + "; ".join(c["message"] for c in conflicts))
    copied = body.copied_item_ids
    inherited_ids = {item.id for item in previous if item.is_inherited}
    if (not all(str(item_id) in seen for item_id in copied.values())
            or len(set(copied.values())) != len(copied)):
        raise HTTPException(422, "Invalid copied schedule item IDs")
    copies = {old: new for old, new in copied.items() if old in inherited_ids}
    submitted = {item.id: item for item in body.items}
    for old in previous:
        replacement = submitted.get(copies.get(old.id, old.id))
        if replacement is not None:
            validate_replacement(old, replacement)
    db.execute("INSERT OR IGNORE INTO personal_schedule_snapshots VALUES (?,?)", (schedule["id"], me))
    db.execute("DELETE FROM schedule_items WHERE schedule_id=? AND user_id=? AND is_personal=1", (schedule["id"], me))
    db.executemany(
        """INSERT INTO schedule_items
           (id, schedule_id, performance_id, user_id, item_type, start_time, end_time, break_name, break_location, marker, is_personal)
           VALUES (?,?,?,?,?,?,?,?,?,?,1)""", rows,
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


def meetup_views(db, group_id, user_id, meetup_id=None):
    rows = [dict(r) for r in db.execute(
        """SELECT m.*, (
               SELECT json_group_object(r.user_id, r.response)
               FROM meetup_responses r JOIN group_members member
                   ON member.user_id=r.user_id AND member.group_id=m.group_id
               WHERE r.meetup_id=m.id
           ) AS responses_json
           FROM meetups m WHERE m.group_id=? AND (? IS NULL OR m.id=?)""",
        (str(group_id), meetup_id, meetup_id),
    )]
    rows.sort(key=lambda r: (parse_time(r["meetup_time"]), r["id"]))
    result = []
    for row in rows:
        responses = json.loads(row.pop("responses_json"))
        result.append(Meetup.model_validate({
            **row, "member_responses": responses, "my_response": responses.get(str(user_id)),
            "accepted_count": sum(reply == "yes" for reply in responses.values()),
        }))
    return result


@router.get("/groups/{group_id}/meetups", response_model=list[Meetup])
def list_meetups(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    return meetup_views(db, group_id, user["id"])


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
    return meetup_views(db, group_id, user["id"], row["id"])[0]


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
