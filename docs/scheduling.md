# Scheduling module (Agent 4)

Files: `backend/scheduling.py` (routes), `backend/scheduling_engine.py` (pure engine, no FastAPI, no DB writes),
`backend/tests/test_scheduling.py` (API), `backend/tests/test_scheduling_engine.py` (engine).

## Permissions

| Action | Who |
|---|---|
| List/get/create schedules, generate/list options, read/replace own personal schedule, create/list meetups, respond | any group member |
| Rename a schedule | schedule author or group creator |
| Activate/deactivate a schedule, apply an option, edit the active shared agenda | group creator |
| Read shared schedule history | any group member |
| Read personal schedule history | the member whose history it is |
| Edit a meetup (location, time, status) | meetup author or group creator |

Non-members get 403, a schedule/option/meetup from another group gets 404, validation problems get 422.

## Schedules and items

Schedules start inactive. Activating a schedule deactivates the previous one. Applying an optimizer option validates its items, writes the shared schedule, and activates it. Reapplying an option to the same schedule preserves its personal snapshots.

Shared rows have `schedule_items.is_personal = 0`. A shared row without a user ID applies to everyone. A generated split row retains its assigned member. Group editors can change or remove a split performance or break as a single agenda entry. An edit applies the same new values to every existing row for that entry and retains the assignments. Newly added entries apply to the whole group.

Personal rows have `is_personal = 1`. A member without a snapshot inherits group-wide entries and their assigned split entries. The first personal save creates an authoritative snapshot of the member's submitted items. This includes an intentionally empty snapshot. Shared agenda edits never alter it. Personal history is scoped to the authenticated caller.

The app's group view lists the shared agenda (`items`) as it is, so a member's personal changes never alter it. The API also returns group attendance, which the app does not display: it combines every member's effective personal plan. It is read-only and computed on each read, so no table stores it. Each performance or break that at least one member attends becomes one entry, with `attendee_ids` in membership order. Performances match on `performance_id`, and breaks match on name, location and exact times. An entry nobody attends is omitted. An entry that exists only in personal plans is included with `is_inherited = false`. A shared entry keeps its shared row's ID, which lets the organizer's editor open it. Its times span the earliest arrival to the latest departure among its attendees. Personal saves never change the shared rows; they only change attendance.

### Shared agenda API

- `GET /api/v1/groups/{group_id}/schedules/{schedule_id}` returns the shared items and revision, plus `attendance`. The iOS group view displays `attendance`, and the agenda editor keeps working on `items`.
- `PATCH /api/v1/groups/{group_id}/schedules/{schedule_id}/agenda` replaces the active schedule's editable performance and break rows. Submit `expected_revision` and the complete editable `items` list. Use existing IDs for edits and new UUIDs for additions. The server supplies assignment information. A missing item removes it from the shared agenda. A stale or inactive draft returns 409.
- `GET /api/v1/groups/{group_id}/schedules/{schedule_id}/history` returns shared edits newest first with the editor, time and before/after values. A meaningful save writes the shared changes and history in the same transaction.

Both editors validate that attendance starts and ends inside the official set and has positive duration. Shared timing checks evaluate individual inherited routes, with stage walking and break conflicts based on actual attendance. Newly introduced hard conflicts block the save. An acknowledged walking warning can be submitted with `allow_walking_conflicts: true`. Meetups use the existing RSVP and proposal endpoints. Generated meetup placeholders remain in the schedule data and the itinerary displays persisted meetups.

Breaks may contain a marker with `map_id`, `x` and `y`. A new or moved marker uses the current festival map revision. Existing markers keep their original revision so saved snapshots can render them against the corresponding image.

## Generation

`POST /schedule-options/generate` (no body; optional query `walking_minutes`, the app's walking allowance, default 10) loads members, festival performances, preferences and saved
`scheduling_constraints`, computes options, stores them in `schedule_options` and returns them. Deterministic for the same data.

Scores per member per set: `must_see=+3`, `interested=+1`, unrated `0`, `skip=-2`, scaled by the share of the set actually seen.

Strategies (duplicates removed, so 0–3 options; returned ranked by score, highest first, and equal scores put fewer stage changes first). A strategy whose schedule loses an artist named by a `required_artist` constraint is left out when another strategy keeps it. When one schedule is left, the engine plans again without one of that schedule's sets and adds the best result as an `alternative` option, as long as it is feasible and loses no required artist:

| option_type | Idea |
|---|---|
| `balanced` | Best response per member: own preferences + 1 point per friend at the same set (2 if a `togetherness` constraint exists). The friend bonus never applies to sets a member marked skip. Starts from the shared path. |
| `max_must_sees` | Same with a +10 bonus for must-sees and only 0.25 per friend. |
| `max_together` | One shared path for the whole group (sum of everyone's points + 1 per extra attendee). Members sit out only sets they are blocked from. |

Assumptions: changing stages takes `walking_minutes`, `DEFAULT_WALK_MINUTES = 10` unless the route passes another value (no walking data in the schema). A set on another
stage is only planned when the walk fits before it starts (`MAX_LATE_FRACTION = 0`), so nobody is planned to arrive late.

Constraints (types from Agent 5's `docs/ai.md`; `user_id` null = everyone):

| type | Effect |
|---|---|
| `required_artist` | treated as must-see |
| `excluded_artist` | never planned |
| `preferred_stage` | +0.5 planning bonus for sets on that stage |
| `break` | a free gap of `duration_minutes` inside `start`–`end`; lowest-value sets in the window are dropped until it fits; persisted as a `break` item |
| `time_window` | only sets fully inside the window |
| `togetherness` | doubles the friend bonus in `balanced` |
| `objective` | `strategy`: plan with that one strategy only; the second option is then the `alternative` |
| `max_walking_time` | `max_minutes`: no stage change needing a longer walk; null: penalty per stage change |
| `meetup` | 15-minute busy slot at `time`; overlapping sets are blocked; persisted as a `meetup` item |

Unknown or invalid constraints are ignored and listed in `feasibility.notes`.

### `details_json`

```json
{
  "strategy": "balanced", "label": "Balanced", "goal": "...", "summary": "Balanced: 3 of 3 must-sees covered, ...",
  "selected_performance_ids": ["..."], "together_performance_ids": ["..."],
  "assignments": {"<user_id>": ["<performance_id>", "..."]},
  "members": [{"user_id": "...", "score": 4.83, "ideal_score": 4.83, "satisfaction": 1.0,
               "must_sees_covered": 1, "must_sees_total": 1, "missed_must_see_artist_ids": [],
               "performance_ids": ["..."], "stage_changes": 1, "tradeoffs": ["Misses must-see Echo (Canopy, 14:00-15:00) to see Nova instead"]}],
  "metrics": {"total_score": 19.83, "must_sees_covered": 3, "must_sees_total": 3, "shared_ratio": 0.929, "fairness": 1.0, "stage_changes": 1},
  "items": [{"item_type": "performance", "performance_id": "...", "user_id": null, "start_time": "...", "end_time": "...", "label": "...", "stage_id": "..."}],
  "feasibility": {"feasible": true, "checks": ["..."], "problems": [], "notes": []},
  "assumptions": {"weights": {"must_see": 3.0, "interested": 1.0, "skip": -2.0, "unrated": 0.0}, "walking_minutes_between_stages": 10, "max_late_fraction": 0.0, "meetup_minutes": 15},
  "constraints_applied": [{"user_id": null, "type": "break", "parameters": {}}],
  "same_as": ["max_must_sees"]
}
```

`score` = `metrics.total_score`. `satisfaction` = member score / best score they could get alone; `fairness` = lowest satisfaction.
`same_as` lists strategies that produced this exact plan. Apply only reads `items`.

## Engine API (for Agent 5)

All importable from `backend.scheduling` (re-exported) or `backend.scheduling_engine`; nothing here imports the AI modules.

```python
generate_options(data: dict) -> list[ScheduleOption]          # Agent 5 contract; computes only, does not store
generate_schedule_options(group_id, constraints=None, db=None, walking_minutes=10) -> list[ScheduleOption]  # loads data + saved constraints; opens its own connection if db is None
load_scheduling_data(db, group_id) -> dict                      # raises LookupError for unknown groups
store_options(db, options) -> None
detect_conflicts(items, walking_minutes=10) -> list[dict]       # one person's items; type "overlap" or "walking"
score_schedule(assignments, performances, preferences, members=None) -> dict
suggest_replacements(data, user_id, current_performance_ids, drop_performance_id=None, limit=3) -> list[dict]
```

`data` keys: `group_id`, `members`, `performances` (`id, artist_id, stage_id, start_time, end_time`, optional `artist_name`, `stage_name`),
`preferences` (`user_id, artist_id, priority`), `constraints` (`{user_id, type, parameters}`; `parameters_json` strings and
`ConstraintCreateRequest` objects are also accepted), optional `walking_minutes`. Extra keys such as `active_schedule` are ignored.

## Limitations

- Walking time is one constant for every pair of stages; the schema has no stage coordinates.
- Meetup list responses include the caller's RSVP and an aggregate accepted count.
