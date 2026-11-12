# Persisted meetup change proposals

A proposal is separate from an attendance response. `yes/no/maybe` continues to mean “I will attend this meetup.” `accepted/rejected` votes on a proposed time/place change.

## Behavior

- Any current group member can propose changing a planned meetup's time and/or location.
- Creating a proposal snapshots the original time/place and the group's current members. The proposer automatically accepts their own proposal.
- The current meetup stays unchanged until every snapshotted member accepts. A one-member group therefore applies its own proposal immediately.
- Any rejection closes the proposal immediately and preserves the original meetup and its attendance replies. The rejecting member's optional note is saved.
- Unanimous acceptance atomically updates the meetup and clears attendance confirmations, since members must reconfirm attendance at the new time/place.
- Votes and resolution survive refresh/relaunch. Retrying the same saved vote is idempotent; changing a submitted vote or voting on another member's resolved proposal returns 409.
- One pending proposal per meetup is enforced in SQLite. Direct time/place PATCH is blocked while a proposal is pending. Cancelling/completing a meetup supersedes its pending proposal.
- Changed group membership or changed original meetup data makes a pending proposal stale. `is_current` is false, and voting returns 409. A member can create a replacement proposal; the stale one is marked superseded. SwiftUI disables stale votes and allows a new proposal from meetup details.
- Group membership protects all reads/writes; other groups cannot access the proposal. Write transactions use BEGIN IMMEDIATE so concurrent replies cannot apply a change after rejection.

## API

All routes require a bearer token and membership in `{group_id}`.

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/groups/{group_id}/meetup-proposals` | None | Array of proposal objects, including resolved history |
| POST | `/api/v1/groups/{group_id}/meetups/{meetup_id}/proposals` | `MeetupProposalCreateRequest`: optional `location`, optional timezone-aware `meetup_time`; at least one effective change required | Proposal object |
| POST | `/api/v1/groups/{group_id}/meetup-proposals/{proposal_id}/respond` | `MeetupProposalResponseRequest`: `response` = `accepted` or `rejected`, optional `note` (max 1000 chars) | Updated proposal object |

`MeetupChangeProposal`: `id`, derived `group_id`, `meetup_id`, `proposed_by`, `proposed_by_name`, `original_location`, `original_meetup_time`, `proposed_location`, `proposed_meetup_time`, `status` (`pending/accepted/rejected/superseded`), `created_at`, nullable `resolved_at`, `is_current`, and `votes`.

Each vote contains `user_id`, `user_name`, `response` (`pending/accepted/rejected`), nullable `note`, and nullable `responded_at`. IDs use UUID strings; timestamps have timezones. Existing API error shape is unchanged. Invalid input returns 422, unauthorized membership 401/403, wrong-group/missing proposal 404, and conflicting/stale/resolved operations 409.

## Schema and upgrade

Startup's idempotent schema initialization adds `meetup_change_proposals` and `meetup_proposal_votes`. Existing meetup and attendance tables are preserved. No database reset, demo seed, device configuration, or provider changes are needed. Restart the updated backend to create the new tables before running the updated app.

## SwiftUI flow

Meetup details → **Propose a time or place change** → review → **Propose change**. A pending-change banner appears in Plan, and proposal history appears on meetup details. **Review proposal** shows original/proposed values, named group replies, optional note, **Reject** and **Accept change**. Reject confirms that the original meetup will stay unchanged, then sends the real API vote. Pull to refresh retrieves the saved meetup and proposal history. Saved offline copies show cached history and disable voting.

The existing Swift mock repository implements the same request shapes for previews/tests; the production app uses the API repository. The former hard-coded Sam proposal UI and local rejection flag were removed.

## Executed validation

- Full backend suite: 117 passed, including 16 proposal cases covering the exact rejection scenario, unanimous approval, attendance separation, persisted history, authorization/group isolation, duplicate pending changes, stale membership/data, cancellation, concurrent rejection/acceptance and additive upgrades.
- Swift suite: 33 passed (five new proposal tests).
- Xcode app and iOS test bundle: build-for-testing succeeds. Device interaction remains unverified; no physical phone configuration was changed.

The legacy bootstrap test that required feature routes to return 501 was replaced by an authentication contract check, since the feature routes on main are now implemented. Schema/OpenAPI counts were updated for the two tables and three endpoints.
