# AI module (Agent 5)

Files: `backend/ai.py` (routes), `ai_constraints.py` (constraint types and their parameters),
`ai_parser.py` (LLM call + grounding), `ai_explain.py` (conflict explanation), `tests/test_ai.py`.

## Endpoints (all require group membership)

| Method | Path | What it does |
|---|---|---|
| POST | `/groups/{id}/ai/parse-request` | Text → `ConstraintCreateRequest` list for the user to confirm. Saves nothing. |
| POST | `/groups/{id}/constraints` | Validate and save one constraint. |
| GET | `/groups/{id}/constraints` | All constraints of the group. |
| DELETE | `/groups/{id}/constraints/{cid}` | Delete. Personal: owner only. Group-wide (`user_id` null): group creator only. |
| POST | `/groups/{id}/ai/suggest-schedules` | Text → constraints for this run only, added to the saved ones → Agent 4 engine → options (stored in `schedule_options`). |
| POST | `/groups/{id}/ai/explain-conflict` | `performance_ids` → plain-text explanation from real data. |

Errors: 403 not a member / not the owner, 404 unknown constraint or performance, 422 invalid or ambiguous request,
502 the LLM call failed or its answer did not match the expected format.

## parameters_json by type

| type | parameters_json |
|---|---|
| `required_artist`, `excluded_artist` | `{"artist_id"}` |
| `preferred_stage` | `{"stage_id"}` |
| `break` | `{"start", "end", "duration_minutes", "label"}` |
| `time_window` | `{"start", "end"}` (either may be null) |
| `togetherness` | `{}` |
| `max_walking_time` | `{"max_minutes"}` (null = walk as little as possible) |
| `meetup` | `{"location", "time"}` |

Times are timezone-aware ISO-8601. `POST /constraints` checks the type and the shape of its parameters (one pydantic
model per type in `ai_constraints.py`). It does not check that an id is on the lineup; the engine ignores a constraint
it cannot use and lists it in the option's `feasibility.notes`.

## Parsing (`ai_parser.py`)

1. `ask_llm` sends the text to an OpenAI-compatible chat API and checks the answer against the `Draft` model.
   A draft only has names and 24-hour clock times, e.g. `{"type": "required_artist", "artist": "Nova"}`.
2. `ground` replaces names with ids and clock times with timestamps, using the group's lineup from Agent 4's
   `load_scheduling_data`. Ids and dates therefore always come from the database, never from the LLM.
3. `validate_constraint` normalizes the result, so what parse returns can be posted to `/constraints` unchanged.

- Config (environment): `AI_API_KEY` (required), `AI_BASE_URL` (default OpenAI), `AI_MODEL` (default `gpt-6-luna`,
  sent with `reasoning_effort: none`). 20 s timeout. Without a key, parse and suggest return 502 "AI_API_KEY is not set on the server".
- Clock times use the date in the text (`2026-11-13`), else the lineup's only day with sets; otherwise 422 "Ambiguous day".
  They are read in the festival's `timezone` (an IANA name such as `America/Detroit`), so "6 pm" means 6 pm where the festival is held.
- Artist and stage names are matched ignoring case against the sets the group can see; an unknown name is 422.

## Suggesting schedules

`suggest-schedules` parses the text the same way, then calls Agent 4's `generate_schedule_options(group_id, constraints, db)`,
which loads the group's data and saved constraints and adds the typed ones. The options are stored with `store_options`
so one can be applied through `POST /schedule-options/{option_id}/apply`. The typed constraints are not saved.

## Conflict explanation (`ai_explain.py`)

For the given performances, sorted by start, one sentence per problem:

- two sets overlap (with both sets' stage and local clock times, and the minutes shared);
- for each overlap, whose must-see is skipped whichever set is kept;
- two sets in a row are on different stages (with the minutes left to walk).

"No conflicts found" when none of these apply.

## Limitations

- No walking-time data in the schema: a stage change is reported with the gap in minutes, not judged against a walking time.
- The LLM path is tested with a mocked provider only.
