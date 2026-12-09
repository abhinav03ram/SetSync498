# AI module (Agent 5)

Two code files, plus `backend/tests/test_ai.py`:

- `backend/ai.py`: the routes, the constraint types, and the three LLM roles: the parser (request text → constraints),
  the coordinator (it proposes a constraint and the engine builds the options again) and the explainer (it writes each
  option's explanation).
- `backend/ai_explain.py`: the explanations built from the group's data without the LLM: conflicts between chosen sets
  (`explain_conflicts`) and a request the plan cannot meet (`check_request`).

Built as a demo: the normal flows work on real data; unusual input is not handled specially (see Limitations).

## Endpoints (all require group membership)

| Method | Path | What it does |
|---|---|---|
| POST | `/groups/{id}/ai/parse-request` | Text → `ConstraintCreateRequest` list for the user to confirm. Saves nothing. |
| POST | `/groups/{id}/constraints` | Check and save one constraint. |
| GET | `/groups/{id}/constraints` | All constraints of the group. |
| DELETE | `/groups/{id}/constraints/{cid}` | Delete one constraint of the group. |
| POST | `/groups/{id}/ai/suggest-schedules` | Text → constraints for this run only, added to the saved ones → Agent 4 engine → options → `refine` (below) → options stored in `schedule_options`. |
| POST | `/groups/{id}/ai/explain-conflict` | `performance_ids`, optional `walking_minutes` (default 10) → plain-text explanation and a recommended alternative, from real data. |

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
| `objective` | `{"strategy"}`: `balanced`, `max_must_sees` or `max_together`; the engine plans with that strategy only | `strategy` |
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

## Generating options: the LLM refines what the engine made

Two routes generate options, and both hand the engine's options to `refine` in `ai.py` before storing them:

- The flow in the app: the member describes a request, `parse-request` returns the constraints, the member checks and
  saves them (`POST /constraints`), then the app calls Agent 4's `POST /schedule-options/generate`, which reads the saved
  constraints. That route calls `refine` with two lines in `backend/scheduling.py` (Agent 4's file):

  ```python
  from .ai import refine
  ...
      options = generate_schedule_options(str(group_id), db=db, walking_minutes=walking_minutes)
      options = refine(db, group_id, [], options, walking_minutes)   # added
      store_options(db, options)
  ```

- `suggest-schedules` parses the text the same way as `parse-request`, calls Agent 4's
  `generate_schedule_options(group_id, constraints, db)` with the typed constraints (they are not saved), then `refine`.

The options are stored with `store_options` so one can be applied through `POST /schedule-options/{option_id}/apply`.

`refine` does three things:

**1. The coordinator loop (`negotiate`).** The LLM improves the options, in a second role (`COORDINATOR_PROMPT`).
The engine already lists each member's tradeoffs in an option ("Misses must-see Nova ... to see Echo instead"): each one is something
a member wanted that the plan does not give them. Up to `MAX_ROUNDS` (2) times:

1. Take the option with the fewest tradeoffs. If it has none, stop.
2. Send its tradeoffs to the coordinator as numbered lines. It answers
   `{"tradeoff": 1, "draft": {"type": "excluded_artist", "artist": "Echo"}}`.
3. The draft is grounded and checked like a parsed one (`build_constraints`) and belongs to the member who has that tradeoff.
4. The engine runs again with that constraint added. The new options are kept only if their best one has fewer tradeoffs
   than before. Otherwise the loop stops and the earlier options stay.

The coordinator only proposes constraints; every schedule is built by the engine.

**2. The explainer (`explain`).** A third role (`EXPLAINER_PROMPT`) gets one line per option, e.g.
"Plan 1: Balanced: 3 of 3 must-sees covered, ... Constraints: excluded_artist. Tradeoffs: Misses must-see Nova (Grove, 09:00-10:00) to see Echo instead ...",
and answers `{"explanations": ["...", "..."]}`: one or two sentences per option on what the constraints changed and what
the plan gives up. Each is stored after the engine's summary as the option's `explanation`, which the app shows under
"Why this plan?". The summary is kept because it says when only one option exists.

If an LLM call in step 1 or 2 fails or its answer cannot be used, the options are returned as they are at that point.

**3. The check of the request (`check_request` in `ai_explain.py`).** An option is not shown if an artist a member
required (`required_artist`, their own or the whole group's) is missing from that member's plan, if the engine found no
room for a member's break ("No room for dinner break between 18:00 and 20:00"), or if it could not apply a constraint
because of its parameters (a 30-minute break in a 10-minute window). `unmet_requests` lists these reasons for one option.
If no option is left it raises 422 with the first option's reasons, e.g. "Your request cannot be met: Misses must-see
Echo (Canopy, 09:00-10:00) to see Nova instead." The coordinator loop uses the same check: a proposal that takes away
an artist a member required is not kept.
The member can delete or change that constraint and generate again.

Repeating the flow refines the schedule: saved constraints add up, and the coordinator works on each new set of options.

On the MVP demo data (`seed_mvp_demo.py`): in the best option Morgan misses two must-sees, each because it plays during
another of their must-sees. With `excluded_artist` for one of those artists the engine returns a plan with one tradeoff
instead of two. The engine never plans a late arrival, so the tradeoffs left for the coordinator are clashes like these.

## AI techniques, and where each one is in `ai.py`

| Technique | Where | What it does |
|---|---|---|
| Context engineering (retrieval from the database into the prompt) | `parse_text`: `artists`, `stages`, `message` | The LLM sees the festival's real names. |
| Self-correction | `parse_text`: the `try` / `except` | A rejected answer goes back to the LLM with the reason, once. |
| Multi-agent (three roles) | `ask_llm(prompt, text)` with `PARSER_PROMPT`, `COORDINATOR_PROMPT` or `EXPLAINER_PROMPT` | One call function, three jobs. |
| Iterative loop with the engine as the tool | `negotiate` | The coordinator proposes a constraint, the engine runs again, the result is kept only if it has fewer tradeoffs. |
| Fallback | `refine`: the `try` / `except` | A failed coordinator or explainer does not fail the request. |

## Conflict explanation (`explain_conflicts` in `ai_explain.py`)

The lineup is turned into Agent 4's `Slot` objects (`load_slots`: sorted by start, with a label such as
`Nova (Grove, 09:00-10:00)` in festival time). For each two chosen sets in a row, one of:

- they overlap: both labels and the minutes shared;
- they are on different stages and the gap is shorter than `walking_minutes` (the app sends its walking allowance): both labels, the gap and the walk.

Then a recommendation for each choice the user has (keep the first set, or keep the second). `recommend` asks Agent 4's
`suggest_replacements` for the sets that play during the dropped set and fit next to every other chosen set, ranked by the user's own
preferences, and takes the first one the user has not marked skip (the engine only offers sets the user reaches on time):
"To keep Nova, you could swap Vale for Lumen (Grove, 10:00-11:00)." The suggestion can be the same artist's other set,
i.e. an alternative time. When no set qualifies it says so: "If you keep Vale, no other set fits in place of Nova."

"No conflicts found" when the sets neither overlap nor leave too little time to change stage.

In the app, "Explain this conflict" is on the fix sheet for the saved plan and on the "Review changes" screen, so a
selection with an overlap is explained before it is saved (an overlap cannot be saved).

## Limitations

- Multi-day festivals: a clock time always means the first day with sets.
- Any group member can add or delete any constraint of the group; the app only offers "whole group" to the organizer.
- Parameter values are not validated, and performance ids that are not on the group's lineup are ignored by explain-conflict.
- No walking-time data in the schema: every pair of stages is the same walk, the app's walking allowance
  (`walking_minutes`, default 10). The app sends it to both generate routes and to explain-conflict.
- When a plan has two separate conflicts, neither gets a recommendation: the engine fits a replacement next to the other chosen sets, and those still conflict.
- The coordinator only sees the tradeoffs of one option, and "better" only means fewer tradeoffs: an adjusted plan can score
  lower on other measures (time with friends, total preference points).
- A `max_walking_time` below the walk between stages keeps a member at one stage.
- `suggest-schedules` makes up to 5 LLM calls (the parser, its one retry, one coordinator call per round, the explainer)
  and the generate route up to 3 (the coordinator's and the explainer's); the app waits 30 seconds.
- Self-correction is one retry. The retry is also used when the user really named an artist the festival does not have.
- The automated tests use a fake chat API. The parser and the coordinator loop were also run by hand against the real
  provider (OpenAI, default model) on 2026-12-07 with the demo data: each LLM call took 1-2 s, a `suggest-schedules`
  request about 3 s.
