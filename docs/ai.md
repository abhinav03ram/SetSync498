# AI module (Agent 5)

Files: `backend/ai.py` (routes), `ai_constraints.py` (types + validation), `ai_parser.py` (demo parser + grounding),
`ai_llm.py` (LLM client), `ai_scheduling.py` (adapter to Agent 4), `ai_explain.py` (conflict explanation), `tests/test_ai.py`.

## Endpoints (all require group membership)

| Method | Path | What it does |
|---|---|---|
| POST | `/groups/{id}/ai/parse-request` | Text → `ConstraintCreateRequest` list for the user to confirm. Saves nothing. |
| POST | `/groups/{id}/constraints` | Validate and save one constraint. |
| GET | `/groups/{id}/constraints` | All constraints of the group. |
| DELETE | `/groups/{id}/constraints/{cid}` | Delete. Personal: owner only. Group-wide (`user_id` null): group creator only. |
| POST | `/groups/{id}/ai/suggest-schedules` | Text + saved constraints + group data → Agent 4 engine → options (stored in `schedule_options`). |
| POST | `/groups/{id}/ai/explain-conflict` | `performance_ids` → plain-text explanation from real data. |

Errors: 403 not a member / not the owner, 404 unknown group/constraint/performance, 422 invalid or ambiguous request,
502 LLM provider failed, 503 scheduling engine not merged yet.

## parameters_json by type

| type | parameters_json |
|---|---|
| `required_artist`, `excluded_artist` | `{"artist_id"}` |
| `preferred_stage` | `{"stage_id"}` |
| `break` | `{"start", "end", "duration_minutes", "label"}` |
| `time_window` | `{"start", "end"}` (either may be null, not both) |
| `togetherness` | `{}` |
| `max_walking_time` | `{"max_minutes"}` (null = walk as little as possible) |
| `meetup` | `{"location", "time"}` |

Times are timezone-aware ISO-8601. Artists must perform at the group's festival; stages must belong to it; times must fall on festival dates.

## Parsing

- No `AI_API_KEY`: demo parser (keyword matching), explanation starts with `[Demo parser: keyword matching, not AI]`.
  Supported phrases: `must see X`, `avoid X` / `skip X`, `30-minute dinner between 6 and 8 pm`, `leave by 9 pm`,
  `stay together`, `reduce walking`, `prefer the Grove stage`, `meet at Canopy at 7 pm`.
- With `AI_API_KEY`: OpenAI-compatible chat API (`AI_BASE_URL`, default OpenAI; `AI_MODEL`, default `gpt-6-luna`, sent with `reasoning_effort: none`),
  20 s timeout, input ≤ 2000 chars, JSON output checked against a schema. On failure: 502, never a demo fallback.
- Both parsers only return names and clock times; ids and timestamps come from the database.
- Clock times use the date in the text (`2026-11-13`), else the festival's only day with sets; otherwise 422 "Ambiguous day".
  Clock times are read in the festival's `timezone` (an IANA name such as `America/Detroit`), so "6 pm" means 6 pm where the festival is held.

## Scheduling engine contract (Agent 4)

```python
# backend/scheduling.py
def generate_options(data: dict) -> list[ScheduleOption]
```

`data` keys: `group_id`, `members`, `performances` (with `artist_name`, `stage_name`), `preferences`,
`active_schedule` (or None), `constraints` (`{user_id, type, parameters}` with parameters already a dict).
The engine only computes; the AI endpoint stores the returned options. Until it exists, suggest returns 503.

## Limitations

- No walking-time data in the schema: stage travel is reported as "different stage, N minutes gap".
- Demo parser understands only the phrases above; the LLM path is tested with a mocked provider only.
- `test_contract.py` (shared) expects every route to return 501 and fails once any route is implemented.
