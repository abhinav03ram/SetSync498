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

### Shared agenda API

- `GET /api/v1/groups/{group_id}/schedules/{schedule_id}` returns the shared items and revision.
- `PATCH /api/v1/groups/{group_id}/schedules/{schedule_id}/agenda` replaces the active schedule's editable performance and break rows. Submit `expected_revision` and the complete editable `items` list. Use existing IDs for edits and new UUIDs for additions. The server supplies assignment information. A missing item removes it from the shared agenda. A stale or inactive draft returns 409.
- `GET /api/v1/groups/{group_id}/schedules/{schedule_id}/history` returns shared edits newest first with the editor, time and before/after values. A meaningful save writes the shared changes and history in the same transaction.

Both editors validate that attendance starts and ends inside the official set and has positive duration. Shared timing checks evaluate individual inherited routes, with stage walking and break conflicts based on actual attendance. Newly introduced hard conflicts block the save. An acknowledged walking warning can be submitted with `allow_walking_conflicts: true`. Meetups use the existing RSVP and proposal endpoints. Generated meetup placeholders remain in the schedule data and the itinerary displays persisted meetups.

Breaks may contain a marker with `map_id`, `x` and `y`. A new or moved marker uses the current festival map revision. Existing markers keep their original revision so saved snapshots can render them against the corresponding image.

## Generation

`POST /schedule-options/generate` reads saved members, performances, preferences and confirmed constraints.
An optional `objective` selects `balanced`, `max_must_sees` or `max_together`. With the default request, all
three strategies propose candidates. A selected objective gives its candidate a place in the returned set
when feasible. Every result is ordered by descending preference score, ascending stage changes, then a
deterministic itinerary key. Scores use `must_see=+3`, `interested=+1`, `unrated=0`, and `skip=-2` per member
per set, scaled by the portion attended. Stage changes are counted along each member's attendance route,
including known-stage rest and meetup stops and excluding overnight gaps.

| option_type | Candidate strategy |
|---|---|
| `balanced` | Member preferences with a bonus for shared sets that the member has not marked skip. |
| `max_must_sees` | Emphasizes must-see attendance in candidate selection. |
| `max_together` | Starts from one shared route, allowing members to sit out blocked sets. |

| Constraint | Effect |
|---|---|
| `required_artist` | Each affected member must attend a set by the artist. Must See ratings remain soft. |
| `excluded_artist` | The affected member cannot attend this artist's sets. |
| `preferred_stage` | Soft planning bonus for sets on that stage. |
| `break` | Required uninterrupted rest inside its permitted window. |
| `time_window` | Hard bounds on scheduling for the affected members. |
| `togetherness` | Increases the friend bonus in the Balanced objective. |
| `max_walking_time` | A numeric limit caps individual walks. An unspecified limit favors fewer changes. |
| `meetup` | A required 15-minute activity at the given time. |

A null constraint owner applies to all members. Final validation expands shared items into individual
timelines and checks actual attendance, overlap, coverage of mandatory events, and contiguous walking.
The optimizer may leave early or arrive late where at least half of a performance can be attended.
A known stage name or ID on a break or meetup supplies a travel location. Other free-text locations
reserve event time without assuming a distance. The engine uses a single walking duration for stage
changes, with a 10-minute backend default. Requests can supply `walking_minutes`, and the app sends
its current walking allowance. Stored options keep that duration for apply-time validation. The
festival database has no stage-pair walking data.

### Alternative search (Trello #25)

When the strategies converge on one plan, the engine first tries low-cost variations (dropping one set
and re-planning). If that still leaves one plan, `member_alternatives` searches each member in turn.
Members are validated independently, so one member's different plan is enough for a distinct option.

Supported model: a member's plan is the set of performances they attend, each for at least half its
length, plus the gap (between which two sets) each required break falls in. Two options are distinct when some
member's attended sets or break gaps differ. Timing-only variants inside the same gap are not
alternatives. Feasible plans are closed under removing a set that no requirement needs, because
removing a set only frees time and widens walking gaps under the single walking duration. So if any
other feasible plan exists, one of these is feasible, and the search tries them in this order:

1. the current plan minus one optional set (same timings, which always succeeds when such a set exists);
2. the current plan plus one set, or with one set swapped for another;
3. another choice of one set per required artist;
4. the same sets with the required breaks in different gaps.

Steps 2-4 only run when the plan has no optional set, so their inputs are small. Each candidate is
checked with `timed_plan`: full attendance first, then an exact search over event orders using
minimum attendance and earliest starts. Every option passes `validate_items`. `test_alternative_completeness.py`
compares the result with an exhaustive 10-minute-grid reference on random single-member festivals,
including partial attendance, exclusions, required artists and breaks.

Result diagnostics distinguish the cases:

| Code | Meaning |
|---|---|
| (none, two or more options) | At least two distinct feasible plans. |
| `no_distinct_alternative` | Exactly one plan exists in the supported model (the search completed). |
| `no_feasible_schedule` | No plan exists. Preceded by `requirement_conflict`, `break_conflict` or `meetup_conflict` when a pair of confirmed requirements cannot hold together. |
| `search_limit` | The node budget (30,000) or the 256-combination cap ran out first. This is not a proof. |

Every diagnostic can carry a `suggestion` (for example "Widen the break's time window"). Suggestions are
never applied automatically.

The generation response is `{options, diagnostics}`. Each diagnostic has a code, message and relevant
member, artist, performance or time fields where applicable. The latest batch and its rank and
diagnostics are persisted atomically, even for an empty result. `GET /schedule-options` returns the
ranked array and `GET /schedule-options?include_diagnostics=true` returns the full envelope. The
current inputs must match the batch snapshot for it to appear. For options created before batch
tracking, generate a new batch to populate the list. Applying an option also validates its items
against current requirements. Regeneration leaves the active and personal schedules untouched.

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
  "same_as": ["max_must_sees"],
  "changes": {"<user_id>": {"baseline": "applied_plan", "added": [], "removed": [], "replaced": [], "adjusted": [],
              "breaks_added": [], "breaks_moved": [], "breaks_removed": [], "requirements": [], "summary": "..."}},
  "explanation": "...", "explained_for": "<user_id>"
}
```

`score` = `metrics.total_score`. `satisfaction` = member score / best score they could get alone; `fairness` = lowest satisfaction.
`same_as` lists strategies that produced this exact plan. Apply only reads `items`.
`changes` and `explanation` come from `ai_explain.explain_changes` (see docs/ai.md). Both generation routes
attach them before storing the batch. `POST /schedule-options/generate` accepts an optional
`baseline_option_id` to compare against an unapplied option instead of the applied group plan.

## Engine API (for Agent 5)

All importable from `backend.scheduling` (re-exported) or `backend.scheduling_engine`; nothing here imports the AI modules.

```python
generate_options(data: dict) -> list[ScheduleOption]          # Compatibility wrapper
generate_options_result(data: dict) -> GenerationResult       # Options plus typed diagnostics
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

- Meetup list responses include the caller's RSVP and an aggregate accepted count.
