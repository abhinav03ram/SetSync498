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
| POST | `/groups/{id}/constraints` | Check and save one constraint. `replaces_id` revises a saved one in the same step; an identical input is not saved twice. |
| GET | `/groups/{id}/constraints` | All constraints of the group. |
| DELETE | `/groups/{id}/constraints/{cid}` | Delete one constraint of the group. |

Members save and delete only their own inputs; whole-group inputs (`user_id` null) are the organizer's (403 otherwise).
`parse-request` sets `replaces_id` on a parsed break with the same label, or on a `time_window` or
`max_walking_time`, when the member already has one. The member sees this on the review screen before confirming.
| POST | `/groups/{id}/ai/suggest-schedules` | Text → constraints for this run only, added to the saved ones → Agent 4 engine → options → coordinator loop (below) → options stored in `schedule_options`. |
| POST | `/groups/{id}/ai/explain-conflict` | The caller's plan (saved, or unsaved `items`) → structured conflicts and validated recommendations. Read-only. |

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
(`REQUIRED_KEYS` in `ai.py`). The engine reports malformed hard requirements in generation diagnostics and records skipped soft constraints in `feasibility.notes`.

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
  `America/Detroit`), so "6 pm" means 6 pm where the festival is held. A break with an earlier end clock than its
  start clock ends the following day.
- Artist and stage names are matched ignoring case against the sets the group can see; an unknown name is 422.

## Suggesting schedules

`suggest-schedules` parses the text and runs the optimizer with saved inputs plus the preview requirements.
It publishes ranked options and diagnostics through the same persistence workflow as standard generation.
Preview requirements are attached to the proposed options for apply-time validation. Saving confirmed
requirements through `POST /constraints` is the workflow for future standard generation.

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

## Conflict explanation (`explain_conflicts` in `ai_explain.py`, Trello #27)

Request: `{performance_ids?, items?, walking_minutes?}`. Without `items` the caller's saved personal plan is
used. `items` (unsaved edits) are checked first: own scope only (403), performances from the group's
lineup, attendance inside the set (422). `performance_ids` narrows the report to those sets, and adds any
not in the plan at full length. Confirmed meetups are part of the day even if the plan omits them.

Detection uses attendance windows, so valid partial attendance is not a conflict:

- `overlap`: any two entries that overlap, consecutive or not;
- `walking`: consecutive located entries on different stages (not across an overnight reset) whose longest
  free stretch between them, after breaks and meetups, is shorter than the walking allowance. The response
  gives `available_minutes`, `required_walk_minutes` and `shortfall_minutes`.

Candidate fixes: leave the earlier set early, arrive late to the later set, shorten both (each keeps at least
half), another set by the same artist, or a different set playing at the same time (not one marked skip).
Each candidate is the complete plan with that change. It is accepted only if the target conflict is gone,
no overlap or short walk appears that was not already there, and the shared validator (`validate_items`, plus
room for required breaks) reports nothing new: required and excluded artists, time windows, walking limits,
breaks and meetups. `resolves_all_conflicts` is false when unrelated conflicts remain. With no accepted
candidate, `no_alternative_reason` says so. The candidate classes are enumerated in full, so this is not a
sampled search. Each recommendation's `proposed_items` is the plan the app opens in the normal personal-plan
review, which saves through `PATCH /personal-schedule` and re-validates.

## Explaining a revised schedule (`explain_changes` in `ai_explain.py`, Trello #28)

The flow: describe a request → `parse-request` → review and correct → `POST /constraints` (confirmed inputs are
the only ones that count) → `POST /schedule-options/generate`, which reads them → options with explanations →
apply, or describe another request. `suggest-schedules` uses the same engine and explanations; its parsed and
coordinator inputs are preview-only `run_constraints` and are marked `preview_only` in the explanation.

For each option and each member, `changes[user_id]` compares the member's share of the option with their share
of the applied group plan (or with `baseline_option_id`). Sets are matched by performance ID: a set in both with
new times is `adjusted`; a removed and an added set at overlapping times are `replaced`; breaks and meetups are
matched by label (`breaks_added`, `breaks_moved`, `breaks_removed`). A reason is given only when the data shows it:
a removed set whose time a new break now uses, an excluded or out-of-window set, an earlier exit followed by a
new break or a walk, a later arrival after a walk. `requirements` restates each confirmed input the option meets
(`hard`) and the soft preferences' outcome. `score_*` and `stage_changes_*` are before/after metrics. With no applied
plan the baseline is `none`. `explanation` is a plain summary for the generating member, prefixed by
"AI adjusted this plan:" when the coordinator changed it. No LLM is involved, so generation works without a provider.

## Limitations

- Multi-day festivals: a parsed clock time always means the first day with sets.
- The festival has no stage-pair walking data: one walking duration applies between any two stages.
- The coordinator only sees the tradeoffs of one option, and "better" only means fewer tradeoffs. Its inputs are
  preview-only and may belong to another member's tradeoff; applying such an option remains the organizer's decision.
- A `max_walking_time` below the configured stage-to-stage walking duration blocks transitions during a festival day.
- `suggest-schedules` makes up to 4 LLM calls (the parser, its one retry, and one coordinator call per round).
- Self-correction is one retry. The LLM path is tested with a mocked provider only.
- Revising a group input and then using "Edit reviewed inputs" removes the revision; the replaced input is not restored.
