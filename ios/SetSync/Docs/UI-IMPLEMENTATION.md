# SetSync native UI

The supplied `SetSync_ClickThrough_FINAL (2).html` is a visual and task reference, not application code or runtime instructions. This app uses SwiftUI throughout, with native navigation, forms, sheets and accessibility semantics. No WebView or HTML execution is included.

## Run

Open `ios/SetSync/SetSync.xcodeproj`. Select **SetSync Demo** for a stateful fictional festival, or **SetSync** for the real planned API. Select an iPhone simulator, preferably iPhone 16. The live scheme defaults to `http://127.0.0.1:8000/api/v1/`; set `SETSYNC_API_BASE_URL` in the scheme environment for a deployed HTTPS API. The URL must include `/api/v1/`. API mode never falls back to demo data. Bearer tokens remain in memory; sign in again after termination. This deliberately avoids persisting credentials in preferences.

Demo: Alex, Forest Crew, all seven artists, Echo's two sets, a group plan and a meetup are preloaded. Changes persist for the session through the mock service. Only an explicit saved copy persists across launches. Festival dates and performers are fictional. Live mode assumes the planned endpoints are implemented, even if main still returns 501.

## Screen and task coverage

| Reference flow | Native implementation |
| --- | --- |
| Artist preferences | Lineup → artist → Must See/Interested/Skip, undo and clear; all performances share artist preference |
| Natural language | Plan → Describe → interpret → editable fields → Generate options → single-option arrow browser |
| Group compromise | Generate/Compare → options → explanation → preview → organizer applies |
| Personal schedule | Mine → event chevron → colored replace/remove actions; bottom + adds full sets; review/save only personal rows |
| Meetup creation | New meetup → location/time → whole-group recipients → preview → share |
| Offline information | Save offline → saved-copy mode → read-only plan, lineup, performance and meetup details |
| Changed meetup | Explicitly labeled demo proposal → review → reject/accept; production limitation below |
| Group creation | Group → create → festival selection → invite |
| Member management | Unified Edit members: stage UUID/demo-contact invitations and removals, Undo, Confirm changes; accept/reject incoming invitations |
| Performance management | Group → Festival data → add/edit/delete, with end-after-start validation |
| Search | Lineup → server search with query escaping, day/stage/Must See filters; local search in saved mode |
| Spotify | Secure system web authorization → matching artists → review → import and apply preferences; preserve existing choices |
| Walking time | Personal timing warnings → explain → proposed fix → review → save |
| Overlap | Later set alternatives or remove conflicting full set; review before applying |

Additional screens cover sign-in/registration, account/offline controls, festival creation/selection, saved planning inputs and group plan management. Small screens, Dynamic Type, system dark mode and VoiceOver use native adaptive controls; no fixed 390×844 canvas.

## Integration boundaries requiring backend coordination

The UI sends the planned URLs, snake_case bodies, bearer authorization, UUIDs and timezone-aware timestamps. It handles 200/201/204 writes, structured errors and query encoding centrally. It does not fabricate success for missing APIs.

1. **Artist/stage/member directories:** the original contract exposes IDs, without directory endpoints or human-readable names. The client accepts optional `artist_name`/`stage_name` on Performance and `name` on GroupMember. Otherwise it displays a shortened ID, never invented names. The performance form accepts existing artist/stage UUIDs in live mode, while demo mode offers names. Invitations require a registered user's UUID because no contact search or invitation-link endpoint was planned. Backend should enrich these responses or add coordinated directory APIs.
2. **Group agenda:** Schedule's original response contains metadata only. The client accepts optional `items`. It also reads saved schedule-options and can render the applied option linked by `schedule_id`, including Agent 4's ID-less preview rows. That option is a generation snapshot, not a substitute for a current group agenda read API; backend should return current items in schedule detail. Personal items use the existing personal-schedule endpoint. Shared rows are copied into new personal IDs before a replacement PATCH, matching Agent 4's ownership rules.
3. **Meetup proposals/replies:** the contract has direct PATCH and current-user respond, with no proposals, voting, recipient selection or list of replies. Production UI shares with the whole group, labels direct edits, and only shows replies returned from this session. The prototype's Sam proposal exists only in explicitly marked demo mode. Do not use production PATCH as pretend proposal acceptance.
4. **Spotify redirect:** `/spotify/connect` must provide an HTTPS `accounts.spotify.com` URL. OAuth must return code/state to `setsync://spotify`; the system authentication session captures them and calls `/spotify/callback`, where the server must validate state and exchange the code. Configure the matching redirect/PKCE behavior with the backend owner. Provider tokens never enter the Swift models. Artist results must map provider artists to the festival's internal artist UUIDs; import receives provider IDs. Only unrated artists are assigned suggestions.
5. **AI parameters:** the app preserves the parser's typed constraint payload, presents editable fields, and submits each reviewed constraint. Group-wide constraints require the organizer. Natural-language results and option details depend on the AI backend; there is no local interpretation in API mode. Multi-request submissions can partially succeed; successfully written rows stay visible rather than reporting an all-or-nothing success.
6. **Walking assumptions:** the user can choose an approximate stage-change allowance. Personal validation uses that allowance. The AI constraint `max_walking_time` has a different meaning (maximum acceptable walking), and should not be confused with a guaranteed route duration. A venue routing API/map is absent; the UI does not invent live maps, locations or exact arrivals.
7. **Group item editing:** no arbitrary group agenda PATCH was planned. Group updates use reviewed generated options; schedule metadata supports rename/activation. Personal attendance uses its own endpoint. Published performance edits are separate organizer actions.

## Tests

Core logic can run on a Mac without a simulator:

```sh
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun swift test --package-path ios/SetSync
```

The package builds the same Models, Networking, Repositories and State as the iOS app. XCTest covers query/auth encoding, empty DELETEs, explicit API errors, snake_case and optional enrichment, persistent mock preferences, personal/group isolation, read-only cache restoration, timing checks, reviewed generation/application, group switching and invitation/meetup writes.

Full iOS validation:

```sh
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild \
  -project ios/SetSync/SetSync.xcodeproj -scheme SetSync \
  -destination 'platform=iOS Simulator,name=iPhone 16' test
```

See VALIDATION.md for actual executed results and remaining runtime limits.

The five presentation-driven revisions and their validation are tracked in [FINAL-UIUX-CHANGES.md](FINAL-UIUX-CHANGES.md).
