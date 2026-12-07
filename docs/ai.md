# AI module (Agent 5)

Two code files, plus `backend/tests/test_ai.py`:

- `backend/ai.py`: the routes, the constraint types, and the two LLM roles: the parser (request text → constraints)
  and the coordinator (it proposes a constraint and the engine builds the options again).
- `backend/ai_explain.py`: the explanations, built from the group's data without the LLM: conflicts between chosen sets
  (`explain_conflicts`) and what a generated option changes for a member (`explain_changes`).

Built as a demo: the normal flows work on real data; unusual input is not handled specially (see Limitations).

## Endpoints (all require group membership)

| Method | Path | What it does |
|---|---|---|
| POST | `/groups/{id}/ai/parse-request` | Text → `ConstraintCreateRequest` list for the user to confirm. Saves nothing. |
| POST | `/groups/{id}/constraints` | Check and save one constraint. |
| GET | `/groups/{id}/constraints` | All constraints of the group. |
| DELETE | `/groups/{id}/constraints/{cid}` | Delete one constraint of the group. |
| POST | `/groups/{id}/ai/suggest-schedules` | Text → constraints for this run only, added to the saved ones → Agent 4 engine → options → coordinator loop (below) → options stored in `schedule_options`. |
| POST | `/groups/{id}/ai/explain-conflict` | `performance_ids` → plain-text explanation and a recommended alternative, from real data. |

Errors: 403 not a member, 422 unknown constraint type / missing parameter / unknown artist or stage / nothing understood,
502 the LLM call failed, its answer was not the expected JSON, or `AI_API_KEY` is not set.

## parameters_json by type

| type | parameters_json | required keys |
|---|---|---|
| `required_artist`, `excluded_artist` | `{"artist_id"}` | `artist_id` |
| `preferred_stage` | `{"stage_id"}` | `stage_id` |
| `break` | `{"start", "end", "duration_minutes", "label"}` | `start`, `end`, `duration_minutes` |
| `time_window` | `{"start", "end"}` | none |
| `togetherness` | `{}` | none |
| `max_walking_time` | `{"max_minutes"}` (absent = walk as little as possible) | none |
| `meetup` | `{"location", "time"}` | `location`, `time` |

Times are timezone-aware ISO-8601. `validate_constraint` only checks that the type is known and its required keys are present
(`REQUIRED_KEYS` in `ai.py`). Values are not checked here: the engine ignores a constraint it cannot use and
lists it in the option's `feasibility.notes`.

## Parsing (`ai.py`)

1. `parse_text` builds the message: the festival's artist and stage names from the lineup, then the request.
   `ask_llm(PARSER_PROMPT, message)` sends it to an OpenAI-compatible chat API and returns the JSON answer; its `drafts`
   list only has names and 24-hour clock times, e.g. `{"type": "required_artist", "artist": "Nova"}`.
2. `ground` builds the parameters: `artist` → `artist_id`, `stage` → `stage_id`, `start`/`end`/`time` → timestamps, the rest
   is copied. The lineup comes from Agent 4's `load_scheduling_data`, so ids and dates always come from the database, never from the LLM.
3. `validate_constraint` checks the result, so what parse returns can be posted to `/constraints` unchanged.
4. If step 2 or 3 rejects the answer (unknown name, missing field), `parse_text` sends the message again with the reason
   ("Your last answer was rejected: Unknown artist 'Nova Band' at this festival. Answer again.") and checks the new answer.
   It does this once; a second rejection is returned as 422.

- Config (environment): `AI_API_KEY` (required), `AI_BASE_URL` (default OpenAI), `AI_MODEL` (default `gpt-6-luna`,
  sent with `reasoning_effort: none`). 20 s timeout.
- Clock times are read on the festival's first day with sets, in the festival's `timezone` (an IANA name such as
  `America/Detroit`), so "6 pm" means 6 pm where the festival is held.
- Artist and stage names are matched ignoring case against the sets the group can see; an unknown name is 422.

## Suggesting schedules

`suggest-schedules` parses the text the same way, then calls Agent 4's `generate_schedule_options(group_id, constraints, db)`,
which loads the group's data and saved constraints and adds the typed ones. The options are stored with `store_options`
so one can be applied through `POST /schedule-options/{option_id}/apply`. The typed constraints are not saved.

Before the options are stored, `negotiate` lets the LLM improve them, in a second role (`COORDINATOR_PROMPT`).
The engine already lists each member's tradeoffs in an option ("Arrives 10 min late to Vale ..."). Up to `MAX_ROUNDS` (2) times:

1. Take the option with the fewest tradeoffs. If it has none, stop.
2. Send its tradeoffs to the coordinator as numbered lines. It answers
   `{"tradeoff": 1, "draft": {"type": "max_walking_time", "max_minutes": 0}, "reason": "..."}`.
3. The draft is grounded and checked like a parsed one (`build_constraints`) and belongs to the member who has that tradeoff.
4. The engine runs again with that constraint added. The new options are kept only if their best one has fewer tradeoffs
   than before; its `explanation` then starts with "AI adjusted this plan: " and the coordinator's reason, which the app
   shows under "Why this plan?". Otherwise the loop stops and the earlier options stay.

The coordinator only proposes constraints; every schedule is built by the engine. If its call fails or its answer cannot
be used, the first options are returned unchanged.

On the demo data: the organizer arrives 10 min late to Vale in the Balanced option. With `max_walking_time` 0 for them the
engine returns a plan with no tradeoffs and 0 stage changes instead of 1, at the cost of less time with friends
(93% → 75% of sets shared) and a lower total preference score (19.83 → 18.0).

## AI techniques, and where each one is in `ai.py`

| Technique | Where | What it does |
|---|---|---|
| Context engineering (retrieval from the database into the prompt) | `parse_text`: `artists`, `stages`, `message` | The LLM sees the festival's real names. |
| Self-correction | `parse_text`: the `try` / `except` | A rejected answer goes back to the LLM with the reason, once. |
| Multi-agent (two roles) | `ask_llm(prompt, text)` with `PARSER_PROMPT` or `COORDINATOR_PROMPT` | One call function, two jobs. |
| Iterative loop with the engine as the tool | `negotiate` | The coordinator proposes a constraint, the engine runs again, the result is kept only if it is better. |
| Fallback | `suggest_schedules`: the `try` / `except` | A failed coordinator does not fail the request. |

## Conflict explanation (`explain_conflicts` in `ai_explain.py`)

The lineup is turned into Agent 4's `Slot` objects (`load_slots`: sorted by start, with a label such as
`Nova (Grove, 09:00-10:00)` in festival time). For each two chosen sets in a row, one of:

- they overlap: both labels and the minutes shared;
- they are on different stages: the minutes left to walk.

Then a recommendation for each choice the user has (keep the first set, or keep the second). `recommend` asks Agent 4's
`suggest_replacements` for the sets that play during the dropped set and fit next to the kept one, ranked by the user's own
preferences, and takes the first one the user reaches on time and has not marked skip:
"To keep Nova, you could swap Vale for Lumen (Grove, 10:00-11:00)." The suggestion can be the same artist's other set,
i.e. an alternative time. When no set qualifies it says so: "If you keep Vale, no other set fits in place of Nova."

"No conflicts found" when the sets neither overlap nor change stage.

## Explaining a revised schedule (`explain_changes` in `ai_explain.py`)

The flow in the app: the member describes a request, `parse-request` returns the constraints, the member checks and saves
them (`POST /constraints`), then the app generates options with Agent 4's `POST /schedule-options/generate`, which reads
the saved constraints. `explain_changes(db, group_id, user_id, options)` is the step after the engine has run:

- For each option it compares the member's sets in that option (the engine's `members` entry) with the sets on their
  current schedule (the group's active schedule: shared sets plus their own) and writes `explanation` into the option's
  `details_json`: the engine's summary, then
  "Compared with your current schedule, this plan adds nothing and drops Kestrel (Grove, 11:00-12:00)."
  The app shows `explanation` under "Why this plan?".
- If an artist the member required (`required_artist`) is missing from their plan, no options are returned: it raises 422
  with the engine's own reasons, e.g.
  "Your request cannot be met: Misses must-see Echo (Canopy, 09:00-10:00) to see Nova instead."
  The member can delete or change that constraint and generate again.

It is called from the generate route with two lines in `backend/scheduling.py` (Agent 4's file):

```python
from .ai_explain import explain_changes
...
    options = generate_schedule_options(str(group_id), db=db)
    options = explain_changes(db, group_id, user["id"], options)   # added
    store_options(db, options)
```

Repeating the flow refines the schedule: saved constraints add up, and each new set of options is compared with the
schedule that is applied at that moment.

## Limitations

- Multi-day festivals: a clock time always means the first day with sets.
- Any group member can add or delete any constraint of the group; the app only offers "whole group" to the organizer.
- Parameter values are not validated, and performance ids that are not on the group's lineup are ignored by explain-conflict.
- No walking-time data in the schema: a stage change is reported with the gap in minutes, not judged against a walking time.
  Recommendations use the engine's fixed 10-minute walk between stages; the app's own walking allowance is not sent to the backend.
- A recommendation only looks at the two sets in conflict, not at the rest of the user's plan.
- `explain_changes` compares with the applied schedule only. Before any option has been applied every set is listed as added.
  Only a missing required artist counts as a request that cannot be met; other constraints show up as changes.
  It explains the plan of the member who generates the options, not the other members' plans.
- The coordinator only sees the tradeoffs of one option, and "better" only means fewer tradeoffs: an adjusted plan can score
  lower on other measures (time with friends, total preference points).
- The engine walks 10 minutes between stages, so a `max_walking_time` below 10 keeps a member at one stage.
- `suggest-schedules` makes up to 4 LLM calls (the parser, its one retry, and one coordinator call per round); the app waits 30 seconds.
- Self-correction is one retry. The retry is also used when the user really named an artist the festival does not have.
- The LLM path is tested with a mocked provider only.
