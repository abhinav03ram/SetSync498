# Unified schedule editing validation

See [Scheduling module](scheduling.md) for API, authorization, and persistence.

## Simulator checks for review

The existing XCTest target covers agenda ordering, split preservation, organizer write authorization, attendance boundaries, break markers, and a two-phase live/offline API scenario. Run the live phase against an isolated backend on port 18724, then stop it and run the offline test on the same simulator with parallel testing disabled.

The repository has no UI automation target. These interactions still need a manual pass on a simulator or device.

1. As the organizer, use the + button in Group Plan to add a set or break. Tap agenda rows to replace and remove sets or edit a break, then review. Cancel once and confirm the agenda is unchanged, then save and reopen. Check the editor and timestamp in History. As a member, verify Group Plan has no + button and its rows are read-only and Mine remains editable.
2. Edit arrival and departure for an overnight set. Verify the festival-local date, the changing timing warnings, reset to the official interval, and the disabled confirmation for a reversed interval.
3. Open an interleaved meetup from both agenda scopes. Check pending proposals and RSVP. Verify a declined meetup is shown with its status.
4. Select, move and remove a break pin. Check the text-only flow without a festival map and confirm a previously pinned break displays on the original image after map replacement.
5. Save offline, stop the backend, and relaunch the app. Open the copy from Saved Festival and check the agenda, break and meetup pins, and disabled editing controls.
