# Scheduling module (Agent 4)

Files: `backend/scheduling.py` (routes), `backend/scheduling_engine.py` (pure engine, no FastAPI, no DB writes),
`backend/tests/test_scheduling.py` (API), `backend/tests/test_scheduling_engine.py` (engine).

## Permissions

| Action | Who |
|---|---|
| List/get/create schedules, generate/list options, read/replace own personal schedule, create/list meetups, respond | any group member |
| Rename a schedule | schedule author or group creator |
| Activate/deactivate a schedule, apply an option | group creator |
| Edit a meetup (location, time, status) | meetup author or group creator |

Non-members get 403, a schedule/option/meetup from another group gets 404, validation problems get 422.

## Schedules and items

- New schedules are inactive. A group has at most one active schedule; activating one (PATCH `is_active: true` or apply) deactivates the rest.
- In a schedule, `schedule_items.user_id = NULL` means the whole group; a user id means that member only.
- **Apply** validates the option's `details_json.items` against current data (sets still in the festival, owners still members),
  writes them into a new schedule named `"<Label> plan"` (or the option's existing `schedule_id`, replacing its items),
  sets `schedule_options.schedule_id`, activates it and returns the `Schedule`. Re-applying is idempotent.
- **GET personal-schedule**: items of the active schedule for the caller: group-wide items plus the caller's own;
  the caller's own items hide group-wide items they overlap (personal overrides). `[]` when nothing is active.
- **PATCH personal-schedule** atomically replaces the caller's own items in the active schedule. Every item must have
  `schedule_id` = active schedule, `user_id` null or the caller, a unique id not used by the group plan or another member,
  `item_type` performance/break/meetup, `end > start`; performance items need a set from the group's festival and must fall
  within it; other types must not reference a set. Items may not overlap each other. Group-wide items and other members'
  items are never touched. 404 when the group has no active schedule.

## Generation

`POST /schedule-options/generate` (no body) loads members, festival performances, preferences and saved
`scheduling_constraints`, computes options, stores them in `schedule_options` and returns them. Deterministic for the same data.

Scores per member per set: `must_see=+3`, `interested=+1`, unrated `0`, `skip=-2`, scaled by the share of the set actually seen.

Strategies (returned in this order, duplicates removed, so 0–3 options):

| option_type | Idea |
|---|---|
| `balanced` | Best response per member: own preferences + 1 point per friend at the same set (2 if a `togetherness` constraint exists). The friend bonus never applies to sets a member marked skip. Starts from the shared path. |
| `max_must_sees` | Same with a +10 bonus for must-sees and only 0.25 per friend. |
| `max_together` | One shared path for the whole group (sum of everyone's points + 1 per extra attendee). Members sit out only sets they are blocked from. |

Assumptions: changing stages takes `DEFAULT_WALK_MINUTES = 10` (no walking data in the schema). Walking can make you late;
a set is only planned when at least 50% of it can be seen, and the item's `start_time` is the arrival time.

Constraints (types from Agent 5's `docs/ai.md`; `user_id` null = everyone):

| type | Effect |
|---|---|
| `required_artist` | treated as must-see |
| `excluded_artist` | never planned |
| `preferred_stage` | +0.5 planning bonus for sets on that stage |
| `break` | a free gap of `duration_minutes` inside `start`–`end`; lowest-value sets in the window are dropped until it fits; persisted as a `break` item |
| `time_window` | only sets fully inside the window |
| `togetherness` | doubles the friend bonus in `balanced` |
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
               "performance_ids": ["..."], "stage_changes": 1, "tradeoffs": ["Arrives 10 min late to Vale (Canopy, 15:00-16:00) ..."]}],
  "metrics": {"total_score": 19.83, "must_sees_covered": 3, "must_sees_total": 3, "shared_ratio": 0.929, "fairness": 1.0, "stage_changes": 1},
  "items": [{"item_type": "performance", "performance_id": "...", "user_id": null, "start_time": "...", "end_time": "...", "label": "...", "stage_id": "..."}],
  "feasibility": {"feasible": true, "checks": ["..."], "problems": [], "notes": []},
  "assumptions": {"weights": {"must_see": 3.0, "interested": 1.0, "skip": -2.0, "unrated": 0.0}, "walking_minutes_between_stages": 10, "max_late_fraction": 0.5, "meetup_minutes": 15},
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
generate_schedule_options(group_id, constraints=None, db=None) -> list[ScheduleOption]  # loads data + saved constraints; opens its own connection if db is None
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
- No endpoint lists a non-active schedule's items; the app sees items through the personal schedule.
- Meetup responses are written but not listed (no endpoint in the contract).
- `test_contract.py` (shared, Agent 1) expects every route to return 501 and fails now that scheduling routes are implemented.
