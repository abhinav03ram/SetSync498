# Unity Music Festival MVP demo

Unity Music Festival — MVP Demo is a fictional event and lineup using real artist names. It takes place in Chicago, IL, on June 12–13, 2027. All times below are local to America/Chicago (CDT, UTC−05:00). The seed stores performance times as UTC ISO 8601 timestamps.

## Run the demo on a Mac

From the repository root, install the backend dependencies with Python 3.12 and populate a new local demo database.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m backend.seed_mvp_demo --local-demo
```

The script creates `backend/data/unity-mvp-demo.db` independently of any database in `.env`. It prints the four demo logins. The shared password for these local accounts is `unity-demo-2027`.

| Profile | Name | Email |
| --- | --- | --- |
| A · Organizer | Alex Rivera | `alex@unity.example` |
| B · Member | Sam Bennett | `sam@unity.example` |
| C · Member | Jordan Lee | `jordan@unity.example` |
| D · Member | Morgan Chen | `morgan@unity.example` |

Start the backend from the same directory and leave it running.

```sh
SETSYNC_DATABASE_PATH="$PWD/backend/data/unity-mvp-demo.db" \
  SETSYNC_TOKEN_SECRET="$(.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))')" \
  ./scripts/run_backend.sh
```

Open `ios/SetSync/SetSync.xcodeproj` in Xcode. Choose the **SetSync** scheme and an iPhone simulator, then press **⌘R**. This scheme uses the local backend at `http://127.0.0.1:8000` by default. Sign in as Alex Rivera, open **Unity Crew**, then choose **Plan → Generate options**. If you previously ran the **SetSync Demo** scheme, sign out of that session before signing in. Natural-language requests need `AI_API_KEY` in the backend environment. Ordinary schedule generation and conflict explanations work without it.

To resume a rehearsal, start the backend with the same database path. To start fresh, pass `--database-path /absolute/path/to/new-demo.db` to the local seed command and use that same path when starting the backend. Local mode requires a new file and preserves an existing file at the chosen path.

## Seed an initialized database

Use four distinct existing SetSync accounts. Assign the organizer to profile A and pass the member emails in B, C, D order. The script resolves the accounts by email and creates their Unity Crew memberships. Spotify credentials are unnecessary.

From the repository root, replace the sample addresses with the four existing emails:

```sh
.venv/bin/python -m backend.seed_mvp_demo \
  --organizer-email 'organizer@example.com' \
  --member-emails 'member-b@example.com' 'member-c@example.com' 'member-d@example.com' \
  --dry-run
```

This read-only check uses the backend's configured `SETSYNC_DATABASE_PATH` or its default `backend/data/setsync.db`. Add `--database-path /absolute/path/to/initialized.db` to check a specific SQLite file. After choosing to seed that database, run the same command with `--dry-run` removed.

The script inserts the demo in one transaction and reports any missing accounts before inserting data. Stable festival and group IDs make subsequent runs a no-op, preserving edits, deleted preferences, and schedules created during rehearsal. The initial group has no saved constraints, generated options, or applied schedule. No reset mode is provided.

## Saturday, June 12

| Stage | Artist | Start | End |
| --- | --- | --- | --- |
| Main Stage | Tate McRae | 14:00 | 15:00 |
| Main Stage | Sabrina Carpenter | 15:10 | 16:10 |
| Main Stage | Dua Lipa | 16:20 | 17:20 |
| Main Stage | SZA | 18:00 | 19:15 |
| Main Stage | The Weeknd | 19:30 | 21:00 |
| Horizon Stage | Glass Animals | 14:00 | 15:00 |
| Horizon Stage | Hozier | 15:00 | 16:00 |
| Horizon Stage | Tame Impala | 16:10 | 17:10 |
| Horizon Stage | The 1975 | 18:00 | 19:15 |
| Horizon Stage | Tyler, The Creator | 19:30 | 21:00 |
| Pulse Stage | John Summit | 14:00 | 15:00 |
| Pulse Stage | Dom Dolla | 15:10 | 16:10 |
| Pulse Stage | Disclosure | 16:20 | 17:20 |
| Pulse Stage | FISHER | 17:50 | 18:50 |
| Pulse Stage | Fred again.. | 19:30 | 21:00 |

## Sunday, June 13

| Stage | Artist | Start | End |
| --- | --- | --- | --- |
| Main Stage | Olivia Rodrigo | 14:00 | 15:00 |
| Main Stage | Billie Eilish | 15:00 | 16:05 |
| Main Stage | Doja Cat | 16:20 | 17:20 |
| Main Stage | Tate McRae | 18:00 | 19:00 |
| Main Stage | Travis Scott | 19:15 | 20:45 |
| Horizon Stage | Arctic Monkeys | 14:00 | 15:00 |
| Horizon Stage | Glass Animals | 15:10 | 16:10 |
| Horizon Stage | Post Malone | 16:20 | 17:20 |
| Horizon Stage | Tame Impala | 18:00 | 19:00 |
| Horizon Stage | Coldplay | 19:15 | 20:45 |
| Pulse Stage | Martin Garrix | 14:00 | 15:00 |
| Pulse Stage | Swedish House Mafia | 15:10 | 16:10 |
| Pulse Stage | Calvin Harris | 16:20 | 17:20 |
| Pulse Stage | Disclosure | 18:00 | 19:00 |
| Pulse Stage | John Summit | 19:15 | 20:45 |

## Profiles

All unlisted artists are marked Skip for that member. An artist's rating applies to both days.

| Member | Must-see | Interested |
| --- | --- | --- |
| A · Organizer, pop and R&B | Sabrina Carpenter, Dua Lipa, SZA, The Weeknd | Tate McRae, Olivia Rodrigo, Billie Eilish, Doja Cat, Post Malone, Coldplay |
| B · Indie and alternative | Hozier, Tame Impala, The 1975, Tyler, The Creator | Glass Animals, Arctic Monkeys, Coldplay, Billie Eilish, Post Malone |
| C · Electronic and house | Dom Dolla, Disclosure, FISHER, Fred again.. | John Summit, Martin Garrix, Swedish House Mafia, Calvin Harris |
| D · Mixed | Dom Dolla, SZA, FISHER, The Weeknd, Fred again.. | Tate McRae, Dua Lipa, John Summit, Disclosure, Doja Cat, Post Malone, Travis Scott, Calvin Harris, Olivia Rodrigo, Billie Eilish |

Must-see is a scored priority. The engine uses +3 for Must-see, +1 for Interested and −2 for Skip. A set on another stage is only planned when the walk fits before it starts. An explicit `required_artist` also raises the artist's priority in the optimizer. The AI-facing generation flow separately checks explicit requirements for the requesting member and can reject the result with HTTP 422.

## Demonstrate the Trello cards

### #25 · Optimization Algorithm #1

Open Unity Crew as A and choose **Plan → Generate options**. The baseline returns Max Must-Sees, Balanced and Max Together. Compare Balanced and Max Together. Balanced splits the crew among the three simultaneous Saturday 14:00 sets and covers more must-sees. Max Together uses a shared path, so a member can attend a set they marked Skip. Open **Why this plan? → All option details** to show the preference points, coverage and stage changes.

### #26 · Optimization Algorithm #2

As A, change Travis Scott from Skip to Must-see, then regenerate. In the validated Balanced option, A switches from Coldplay to Travis Scott for Sunday's 19:15 slot. Restore the original preference before filming the later scenarios. The engine ranks distinct assignments by preference score, then by fewer stage changes when scores tie. Duplicate strategies are listed in `same_as`.

For the selected objective, open **Planning inputs**, pick **Stay together** under **Objective** and choose **Save objective for the group**, then regenerate. The engine plans with that strategy only: the options are Max Together and an Alternative built with the same strategy. Delete the saved input before filming the later scenarios.

The controlled fixture below demonstrates the stage-change tie-break between equal-scoring paths.

### #27 · Conflict Explanation and Recommendations

As A, use the plan editor to preview Saturday's Tate McRae and Hozier as full sets. In the review screen choose **Explain this conflict**. The sets leave zero minutes to cross from Main to Horizon. The backend recommends keeping Tate McRae and swapping Hozier for Sabrina Carpenter on Main. Preview this pair on its own to keep the explanation focused.

The explanation uses the app's walking allowance, 15 minutes by default. Tate McRae → Dom Dolla leaves 10 minutes: it is a walking conflict at 15 minutes and no conflict once the allowance is set to 10. Glass Animals → Hozier is a same-stage handoff with zero gap and no walk. The Weeknd and Fred again.. overlap for 90 minutes. D's Saturday SZA and FISHER sets overlap for 50 minutes.

### #28 · Combine AI + Optimization

As A, open **Describe a request**, select **Only me**, and enter:

> I need a 30-minute dinner break between 5:20 PM and 6:00 PM.

Choose **Interpret request**, review the parsed break, then **Generate options**. You can also enter the same text under **Planning inputs → AI recommendations → Suggest schedules**. The review flow saves its input, while Suggest schedules uses the parsed input for that generation.

The isolated run used the actual Suggest schedules handler with mocked provider responses. Before coordination, the fewest-tradeoffs option (Max Must-Sees) listed three entries: A's dinner break and D's two missed must-sees, Fred again.. (it plays during The Weeknd) and SZA (it plays during FISHER). The mock coordinator targeted D with `excluded_artist` for Fred again... The engine regenerated and accepted the change because the fewest-tradeoffs option went from three entries to two. A second mocked proposal, `togetherness`, removed nothing and was dropped. Open **Why this plan?** to show the resulting explanation and use **All option details** to check which member and constraint the coordinator selected.

To demonstrate the explicit infeasibility response, sign in as D, use **Only me**, and enter:

> I must attend both The Weeknd and Fred again.. on Saturday. Treat both as required.

Check that the interpretation contains two `required_artist` inputs. The two full sets occupy the same 19:30–21:00 window. The isolated AI attendance check returned HTTP 422 and named the missed set, Fred again... Remove saved demo inputs after trying the review flow so they do not carry into the next shot.

### #30 · Rest & Pacing Optimization

For A, reuse the 17:20–18:00 dinner request. With the engine alone, Balanced places A's 30-minute break from 17:20 to 17:50 between Dua Lipa and SZA on Main Stage.

For D, start from the original preferences and enter:

> I need an uninterrupted 30-minute dinner break between 5:20 PM and 5:50 PM.

D's Balanced path has exactly 30 minutes from Dua Lipa on Main to FISHER on Pulse. Reserving 10 minutes for walking leaves 20 minutes for rest. The optimizer leaves the break unplaced and lists “No room for dinner break between 17:20 and 17:50” in D's trade-offs. The AI-facing generation flow then returns HTTP 422 with that sentence in place of options, so the app shows the conflict.

## Validated results

These metrics came from the optimizer against a temporary SQLite database with four test accounts. Each baseline option passed the application option-item validator and the per-member timing checks. The baseline returned the same strategy and score pairs across all 24 possible account-ID orderings. The numbers use the backend's default 10-minute walk.

| Scenario and option | Preference points | Must-sees | Shared visits | Fairness | Stage changes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline · Max Must-Sees | 74.00 | 15/17 | 57.5% | 1.000 | 10 |
| Baseline · Balanced | 73.00 | 15/17 | 61.5% | 0.950 | 12 |
| Baseline · Max Together | 2.00 | 8/17 | 100% | 0.000 | 28 |
| A changes Travis Scott to Must-see · Balanced | 75.00 | 16/18 | 56.4% | 0.950 | 10 |
| A requests dinner, before coordination · Max Must-Sees | 74.00 | 15/17 | 57.5% | 1.000 | 10 |
| A requests dinner, after mocked coordination · Max Must-Sees | 74.00 | 15/16 | 57.5% | 1.000 | 10 |
| D requests 17:20–17:50 dinner · Balanced from the engine alone, break unplaced | 73.00 | 15/17 | 61.5% | 0.950 | 12 |

Shared visits are the share of member visits with at least one friend present. Fairness is the lowest member satisfaction relative to their solo preference score. Baseline Balanced member preference scores for A through D were 18.00, 19.00, 20.00 and 16.00.

Database checks verified 30 performances, 25 artists, 3 stages, 100 preferences and valid foreign keys. Every set lasted 60–90 minutes within one Chicago festival day. No stage had overlapping sets. A repeat seed preserved a renamed group and a deleted preference. A missing account and a forced late-insert failure both left an empty demo fixture unchanged.

The full backend suite reported 168 passes and three failures. All three failures also reproduced before these demo files were added. Two tests expect seven sets in the legacy seed, which now supplies eight. The third Spotify test expects keyword parameters from a call that supplies them positionally.

### Controlled stage-change fixture

Use a temporary database already seeded with the four test accounts. Select one member and Saturday's John Summit, Sabrina Carpenter, and Dom Dolla sets, all rated Interested. Both paths score 2.00, with enough time to reach either 15:10 set. The engine ranks John Summit → Dom Dolla (zero stage changes) above John Summit → Sabrina Carpenter (one stage change). This fixture runs in memory using rows from the seeded lineup.

```python
import json
from backend.database import transaction
from backend.seed_mvp_demo import DATES, GROUP_ID, demo_id
from backend.scheduling_engine import generate_options, load_scheduling_data

with transaction("/absolute/path/to/isolated-demo.db") as db:
    data = load_scheduling_data(db, GROUP_ID)

user = data["members"][0]
names = ("John Summit", "Sabrina Carpenter", "Dom Dolla")
set_ids = {demo_id(f"set/{DATES[0]}/{name}"): name for name in names}
fixture = {
    **data,
    "constraints": [],
    "members": [user],
    "performances": [p for p in data["performances"] if p["id"] in set_ids],
    "preferences": [
        {"user_id": user, "artist_id": demo_id(f"artist/{name}"), "priority": "interested"}
        for name in names
    ],
}
for option in generate_options(fixture):
    details = json.loads(option.details_json)
    print([set_ids[p] for p in details["assignments"][user]],
          option.score, details["metrics"]["stage_changes"])
```

## Limits of the current implementation

- A live AI provider was not exercised. Only the parser, coordinator and explainer provider replies were mocked. The handlers grounded the inputs and ran the existing optimizer and attendance check. A live provider may choose different trade-offs. Conflict explanations for selected sets run directly from backend data without a provider.
- The engine never plans a late arrival: a set on another stage is only planned when the walk fits before it starts. The optimizer does not search early departures to resolve overlapping advertised sets.
- The engine's feasibility flag can remain true with an unplaced break. The AI-facing generation flow rejects that result, and the mutually required headliners, with HTTP 422.
- Natural-language clock times are grounded on the first day in the lineup. Use the Saturday requests above.
- The fixture checks were performed against the backend. The iOS actions are recording instructions based on the current UI.

## Suggested recording sequence

1. Show the fictional lineup, the four profiles and the empty Plan screen.
2. Generate and compare the two baseline options, then flip A's Travis Scott rating and show the changed Sunday slot. Restore the rating.
3. Preview the Tate McRae → Hozier conflict and show the Sabrina Carpenter recommendation.
4. Enter A's dinner request, show the interpreted input and compare the resulting plan. Show B's coordination change if the provider selects it.
5. Show D's walking-versus-rest trade-off and the rejection for requiring both headliners. Apply a feasible option as the organizer for the final agenda shot.
