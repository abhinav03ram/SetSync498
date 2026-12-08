# REST contract

Base: `/api/v1`. JSON uses snake_case. UUID identifiers, timezone-aware ISO-8601 timestamps. Lists return bare arrays. Errors: `{"code":"501","message":"..."}` (also 401,403,404,422,500). No pagination at bootstrap. Deletes will return 200 with JSON null. Every feature route currently returns 501 after request validation; feature agents must add authentication with `current_user`, `require_member`, or `require_creator`. Register/login and OAuth callback are public; other feature routes require bearer auth when implemented. OAuth connect returns authorization_url; callback validates one-time state and returns explanation. Search requires q; optional festival_id. Callback requires code and state.

|Method|Path|Request|Success response|Owner|
|---|---|---|---|---|
|POST|`/api/v1/auth/register`|RegistrationRequest|AuthResponse|groups|
|POST|`/api/v1/auth/login`|LoginRequest|AuthResponse|groups|
|GET|`/api/v1/users/me`|—|User|groups|
|GET|`/api/v1/groups`|—|list[Group]|groups|
|POST|`/api/v1/groups`|GroupCreateRequest|Group|groups|
|GET|`/api/v1/groups/{group_id}`|—|Group|groups|
|GET|`/api/v1/groups/{group_id}/members`|—|list[GroupMember]|groups|
|DELETE|`/api/v1/groups/{group_id}/members/{user_id}`|—|null|groups|
|POST|`/api/v1/groups/{group_id}/invitations`|InvitationCreateRequest|Invitation|groups|
|GET|`/api/v1/invitations`|—|list[Invitation]|groups|
|POST|`/api/v1/invitations/{invitation_id}/accept`|—|Invitation|groups|
|POST|`/api/v1/invitations/{invitation_id}/reject`|—|Invitation|groups|
|GET|`/api/v1/festivals`|—|list[Festival]|festivals|
|POST|`/api/v1/festivals`|FestivalCreateRequest|Festival|festivals|
|GET|`/api/v1/festivals/{festival_id}`|—|Festival|festivals|
|GET|`/api/v1/festivals/{festival_id}/performances`|—|list[Performance] (published lineup only)|festivals|
|GET|`/api/v1/performances/search`|— (`q`, optional `festival_id`, `group_id`)|list[Performance]|festivals|
|GET|`/api/v1/groups/{group_id}/performances`|—|list[Performance] (published + this group's)|festivals|
|POST|`/api/v1/groups/{group_id}/performances`|PerformanceCreateRequest|Performance|festivals|
|PATCH|`/api/v1/groups/{group_id}/performances/{performance_id}`|PerformanceUpdateRequest|Performance|festivals|
|DELETE|`/api/v1/groups/{group_id}/performances/{performance_id}`|—|null|festivals|
|GET|`/api/v1/groups/{group_id}/stages`|—|list[Stage] (published + this group's)|festivals|
|POST|`/api/v1/groups/{group_id}/stages`|StageCreateRequest|Stage|festivals|
|PATCH|`/api/v1/groups/{group_id}/stages/{stage_id}`|StageUpdateRequest|Stage|festivals|
|DELETE|`/api/v1/groups/{group_id}/stages/{stage_id}`|—|null|festivals|
|GET|`/api/v1/artists`|— (`q`, optional `limit`)|list[Artist]|festivals|
|POST|`/api/v1/artists`|ArtistCreateRequest|Artist (existing one if the name matches)|festivals|
|GET|`/api/v1/groups/{group_id}/preferences`|—|list[ArtistPreference]|festivals|
|PUT|`/api/v1/groups/{group_id}/preferences/{artist_id}`|ArtistPreferenceRequest|ArtistPreference|festivals|
|DELETE|`/api/v1/groups/{group_id}/preferences/{artist_id}`|—|null|festivals|
|GET|`/api/v1/spotify/connect`|—|SpotifyConnectResponse|festivals|
|GET|`/api/v1/spotify/callback`|—|ExplanationResponse|festivals|
|GET|`/api/v1/spotify/artists`|—|list[Artist]|festivals|
|POST|`/api/v1/spotify/import`|SpotifyImportRequest|list[Artist]|festivals|
|GET|`/api/v1/spotify/recommendations`|—|list[Artist]|festivals|
|POST|`/api/v1/groups/{group_id}/schedules`|ScheduleCreateRequest|Schedule|scheduling|
|GET|`/api/v1/groups/{group_id}/schedules`|—|list[Schedule]|scheduling|
|GET|`/api/v1/groups/{group_id}/schedules/{schedule_id}`|—|Schedule|scheduling|
|PATCH|`/api/v1/groups/{group_id}/schedules/{schedule_id}`|ScheduleUpdateRequest|Schedule|scheduling|
|POST|`/api/v1/groups/{group_id}/schedule-options/generate`|—|ScheduleGenerationResponse|scheduling|
|GET|`/api/v1/groups/{group_id}/schedule-options`|—|list[ScheduleOption]|scheduling|
|POST|`/api/v1/groups/{group_id}/schedule-options/{option_id}/apply`|—|Schedule|scheduling|
|GET|`/api/v1/groups/{group_id}/personal-schedule`|—|list[ScheduleItem]|scheduling|
|PATCH|`/api/v1/groups/{group_id}/personal-schedule`|PersonalScheduleRequest|list[ScheduleItem]|scheduling|
|POST|`/api/v1/groups/{group_id}/meetups`|MeetupCreateRequest|Meetup|scheduling|
|GET|`/api/v1/groups/{group_id}/meetups`|—|list[Meetup]|scheduling|
|PATCH|`/api/v1/groups/{group_id}/meetups/{meetup_id}`|MeetupUpdateRequest|Meetup|scheduling|
|POST|`/api/v1/groups/{group_id}/meetups/{meetup_id}/respond`|MeetupResponseRequest|MeetupResponse|scheduling|
|POST|`/api/v1/groups/{group_id}/ai/parse-request`|NaturalLanguageRequest|ParsedConstraintResponse|ai|
|POST|`/api/v1/groups/{group_id}/constraints`|ConstraintCreateRequest|SchedulingConstraint|ai|
|GET|`/api/v1/groups/{group_id}/constraints`|—|list[SchedulingConstraint]|ai|
|DELETE|`/api/v1/groups/{group_id}/constraints/{constraint_id}`|—|null|ai|
|POST|`/api/v1/groups/{group_id}/ai/suggest-schedules`|NaturalLanguageRequest|ScheduleGenerationResponse|ai|
|POST|`/api/v1/groups/{group_id}/ai/explain-conflict`|ConflictRequest|ExplanationResponse|ai|

**Group-added lineup.** A festival's published (seeded) stages and performances have `group_id` null and are read-only through the API. Any member of a group can add stages and performances for that group; they are visible to, and editable or deletable by, that group's members only, and never appear in another group's lineup, search, schedule generation or AI parsing. A group-added set is rejected with 409 if it overlaps, on the same stage or by the same artist, any set the group can see. Deleting a group-added set removes it from the group's saved plans; changing its times moves plan items with it. A group-added stage can't be deleted while a set uses it. Artists are shared by every group: `POST /artists` reuses an artist whose name matches ignoring case and outer spaces.

Exact field definitions are centralized in `backend/models.py` and `backend/schemas.py`. Generated `/openapi.json` is the machine-readable complete contract, including required fields, formats and enums. A checked-in snapshot is in `docs/openapi.json`. Personal schedule PATCH replaces the authenticated user’s items atomically; item IDs and schedule ownership must be validated. Schedule generation accepts an optional `{"objective":"balanced"}` body (`balanced`, `max_must_sees`, or `max_together`) and an optional `walking_minutes` integer. It returns ranked options and structured diagnostics. Option retrieval returns the ranked list by default and accepts `include_diagnostics=true` for the same result envelope. AI suggestions accept natural language and an optional walking allowance, and include persisted constraints; conflict explanation accepts performance_ids. Spotify import accepts provider IDs.

## Schema fields

Fields marked optional may be omitted; nullable fields accept null.

### APIError

- `code` (required): `{"type":"string","title":"Code"}`
- `message` (required): `{"type":"string","title":"Message"}`

### Artist

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `name` (required): `{"type":"string","title":"Name"}`
- `spotify_id` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Spotify Id"}`

### ArtistPreference

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `user_id` (required): `{"type":"string","format":"uuid","title":"User Id"}`
- `artist_id` (required): `{"type":"string","format":"uuid","title":"Artist Id"}`
- `priority` (required): `{"type":"string","enum":["must_see","interested","skip"],"title":"Priority"}`

### ArtistPreferenceRequest

- `priority` (required): `{"type":"string","enum":["must_see","interested","skip"],"title":"Priority"}`

### AuthResponse

- `access_token` (required): `{"type":"string","title":"Access Token"}`
- `token_type` (optional): `{"type":"string","title":"Token Type","default":"bearer"}`
- `user` (required): `{"$ref":"#/components/schemas/User"}`

### ConflictRequest

- `performance_ids` (required): `{"items":{"type":"string","format":"uuid"},"type":"array","title":"Performance Ids"}`

### ConstraintCreateRequest

- `user_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"User Id"}`
- `type` (required): `{"type":"string","title":"Type"}`
- `parameters_json` (required): `{"type":"string","title":"Parameters Json"}`

### ExplanationResponse

- `explanation` (required): `{"type":"string","title":"Explanation"}`

### Festival

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `name` (required): `{"type":"string","title":"Name"}`
- `location` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Location"}`
- `start_date` (optional): `{"anyOf":[{"type":"string","format":"date"},{"type":"null"}],"title":"Start Date"}`
- `end_date` (optional): `{"anyOf":[{"type":"string","format":"date"},{"type":"null"}],"title":"End Date"}`
- `timezone` (optional): `{"type":"string","default":"UTC","title":"Timezone"}` IANA zone where the festival takes place (e.g. `America/Detroit`); clock times people type are read in it. Unknown names are rejected with 422.

### FestivalCreateRequest

- `name` (required): `{"type":"string","title":"Name"}`
- `location` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Location"}`
- `start_date` (optional): `{"anyOf":[{"type":"string","format":"date"},{"type":"null"}],"title":"Start Date"}`
- `end_date` (optional): `{"anyOf":[{"type":"string","format":"date"},{"type":"null"}],"title":"End Date"}`
- `timezone` (optional): `{"type":"string","default":"UTC","title":"Timezone"}` IANA zone where the festival takes place (e.g. `America/Detroit`); clock times people type are read in it. Unknown names are rejected with 422.

### Group

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `name` (required): `{"type":"string","title":"Name"}`
- `festival_id` (required): `{"type":"string","format":"uuid","title":"Festival Id"}`
- `creator_id` (required): `{"type":"string","format":"uuid","title":"Creator Id"}`
- `created_at` (required): `{"type":"string","format":"date-time","title":"Created At"}`

### GroupCreateRequest

- `name` (required): `{"type":"string","title":"Name"}`
- `festival_id` (required): `{"type":"string","format":"uuid","title":"Festival Id"}`

### GroupMember

- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `user_id` (required): `{"type":"string","format":"uuid","title":"User Id"}`
- `joined_at` (required): `{"type":"string","format":"date-time","title":"Joined At"}`
- `name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Name"}`
- `email` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Email"}`

### HTTPValidationError

- `detail` (optional): `{"items":{"$ref":"#/components/schemas/ValidationError"},"type":"array","title":"Detail"}`

### Invitation

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `invited_user_id` (required): `{"type":"string","format":"uuid","title":"Invited User Id"}`
- `invited_by` (required): `{"type":"string","format":"uuid","title":"Invited By"}`
- `status` (required): `{"type":"string","title":"Status"}`
- `created_at` (required): `{"type":"string","format":"date-time","title":"Created At"}`
- `group_name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Group Name"}`
- `invited_by_name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Invited By Name"}`
- `invited_user_name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Invited User Name"}`

### InvitationCreateRequest

- `email` (required): `{"type":"string","title":"Email"}`

### LoginRequest

- `email` (required): `{"type":"string","title":"Email"}`
- `password` (required): `{"type":"string","title":"Password"}`

### Meetup

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `location` (required): `{"type":"string","title":"Location"}`
- `meetup_time` (required): `{"type":"string","format":"date-time","title":"Meetup Time"}`
- `created_by` (required): `{"type":"string","format":"uuid","title":"Created By"}`
- `status` (required): `{"type":"string","title":"Status"}`

### MeetupCreateRequest

- `location` (required): `{"type":"string","title":"Location"}`
- `meetup_time` (required): `{"type":"string","format":"date-time","title":"Meetup Time"}`

### MeetupResponse

- `meetup_id` (required): `{"type":"string","format":"uuid","title":"Meetup Id"}`
- `user_id` (required): `{"type":"string","format":"uuid","title":"User Id"}`
- `response` (required): `{"type":"string","title":"Response"}`

### MeetupResponseRequest

- `response` (required): `{"type":"string","enum":["yes","no","maybe"],"title":"Response"}`

### MeetupUpdateRequest

- `location` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Location"}`
- `meetup_time` (optional): `{"anyOf":[{"type":"string","format":"date-time"},{"type":"null"}],"title":"Meetup Time"}`
- `status` (optional): `{"anyOf":[{"type":"string","enum":["planned","cancelled","completed"]},{"type":"null"}],"title":"Status"}`

### NaturalLanguageRequest

- `text` (required): `{"type":"string","maxLength":10000,"minLength":1,"title":"Text"}`

### ParsedConstraintResponse

- `constraints` (required): `{"items":{"$ref":"#/components/schemas/ConstraintCreateRequest"},"type":"array","title":"Constraints"}`
- `explanation` (required): `{"type":"string","title":"Explanation"}`

### Performance

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `festival_id` (required): `{"type":"string","format":"uuid","title":"Festival Id"}`
- `artist_id` (required): `{"type":"string","format":"uuid","title":"Artist Id"}`
- `stage_id` (required): `{"type":"string","format":"uuid","title":"Stage Id"}`
- `start_time` (required): `{"type":"string","format":"date-time","title":"Start Time"}`
- `end_time` (required): `{"type":"string","format":"date-time","title":"End Time"}`
- `artist_name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Artist Name"}`
- `stage_name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Stage Name"}`

### PerformanceCreateRequest

- `artist_id` (required): `{"type":"string","format":"uuid","title":"Artist Id"}`
- `stage_id` (required): `{"type":"string","format":"uuid","title":"Stage Id"}`
- `start_time` (required): `{"type":"string","format":"date-time","title":"Start Time"}`
- `end_time` (required): `{"type":"string","format":"date-time","title":"End Time"}`

### PerformanceUpdateRequest

- `artist_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"Artist Id"}`
- `stage_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"Stage Id"}`
- `start_time` (optional): `{"anyOf":[{"type":"string","format":"date-time"},{"type":"null"}],"title":"Start Time"}`
- `end_time` (optional): `{"anyOf":[{"type":"string","format":"date-time"},{"type":"null"}],"title":"End Time"}`

### PersonalScheduleRequest

- `items` (required): `{"items":{"$ref":"#/components/schemas/ScheduleItem"},"type":"array","title":"Items"}`

### RegistrationRequest

- `name` (required): `{"type":"string","minLength":1,"title":"Name"}`
- `email` (required): `{"type":"string","minLength":3,"title":"Email"}`
- `password` (required): `{"type":"string","minLength":8,"title":"Password"}`

### Schedule

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `name` (required): `{"type":"string","title":"Name"}`
- `created_by` (required): `{"type":"string","format":"uuid","title":"Created By"}`
- `created_at` (required): `{"type":"string","format":"date-time","title":"Created At"}`
- `is_active` (required): `{"type":"boolean","title":"Is Active"}`

### ScheduleCreateRequest

- `name` (required): `{"type":"string","title":"Name"}`

### ScheduleGenerationResponse

- `options` (required): `{"items":{"$ref":"#/components/schemas/ScheduleOption"},"type":"array","title":"Options"}`

### ScheduleItem

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `schedule_id` (required): `{"type":"string","format":"uuid","title":"Schedule Id"}`
- `performance_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"Performance Id"}`
- `user_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"User Id"}`
- `item_type` (required): `{"type":"string","title":"Item Type"}`
- `start_time` (required): `{"type":"string","format":"date-time","title":"Start Time"}`
- `end_time` (required): `{"type":"string","format":"date-time","title":"End Time"}`

### ScheduleOption

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `schedule_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"Schedule Id"}`
- `option_type` (required): `{"type":"string","title":"Option Type"}`
- `score` (required): `{"type":"number","title":"Score"}`
- `details_json` (required): `{"type":"string","title":"Details Json"}`

### ScheduleUpdateRequest

- `name` (optional): `{"anyOf":[{"type":"string"},{"type":"null"}],"title":"Name"}`
- `is_active` (optional): `{"anyOf":[{"type":"boolean"},{"type":"null"}],"title":"Is Active"}`

### SchedulingConstraint

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `group_id` (required): `{"type":"string","format":"uuid","title":"Group Id"}`
- `user_id` (optional): `{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}],"title":"User Id"}`
- `type` (required): `{"type":"string","title":"Type"}`
- `parameters_json` (required): `{"type":"string","title":"Parameters Json"}`

### SpotifyConnectResponse

- `authorization_url` (required): `{"type":"string","title":"Authorization Url"}`

### SpotifyImportRequest

- `artist_ids` (required): `{"items":{"type":"string"},"type":"array","title":"Artist Ids"}`

### User

- `id` (required): `{"type":"string","format":"uuid","title":"Id"}`
- `name` (required): `{"type":"string","title":"Name"}`
- `email` (required): `{"type":"string","title":"Email"}`
- `created_at` (required): `{"type":"string","format":"date-time","title":"Created At"}`

### ValidationError

- `loc` (required): `{"items":{"anyOf":[{"type":"string"},{"type":"integer"}]},"type":"array","title":"Location"}`
- `msg` (required): `{"type":"string","title":"Message"}`
- `type` (required): `{"type":"string","title":"Error Type"}`
- `input` (optional): `{"title":"Input"}`
- `ctx` (optional): `{"type":"object","title":"Context"}`

## Meetup proposal extension

Three authenticated group-member endpoints extend the original contract:

- `GET /api/v1/groups/{group_id}/meetup-proposals` → `list[MeetupChangeProposal]`.
- `POST /api/v1/groups/{group_id}/meetups/{meetup_id}/proposals`, body `MeetupProposalCreateRequest` (`location?`, `meetup_time?`) → `MeetupChangeProposal`.
- `POST /api/v1/groups/{group_id}/meetup-proposals/{proposal_id}/respond`, body `MeetupProposalResponseRequest` (`response: accepted|rejected`, `note?`) → `MeetupChangeProposal`.

See [meetup-proposals.md](meetup-proposals.md) for exact response fields, unanimous acceptance, rejection preserving the original, concurrency, stale proposals, and attendance separation. This supersedes the original omission of proposal operations; the existing direct PATCH and attendance response endpoints remain distinct.

## Reusable Spotify authorization

- `GET /api/v1/spotify/status` → `SpotifyConnectionStatus { connected: bool }`, bearer-authenticated and scoped to the current user. No credentials are returned. Reports whether stored authorization can be reused; real provider validity is checked by subsequent artist requests.
- `GET /api/v1/spotify/recommendations` accepts optional `festival_id` and returns matching festival artist IDs with provider IDs. Artist collection/import remains separate; unmatched listening artists can still be imported as artist data.

See [spotify-preauthorization.md](spotify-preauthorization.md) for one-time Mac consent and reuse during the phone video demo.
