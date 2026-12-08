# Offline Schedule and Reunion Map · Trello #24

## Festival ownership and map revisions

A custom festival records the account that created it. That account can upload or replace its map from **Group → Festival data → Manage festival map**. The festival chooser also offers **Manage map** on the owner’s festival rows. When an upload fails after creation, **Retry map upload** uses the festival that was just created.

Map downloads follow festival visibility. Signed-in users can download a festival’s image, while meetup and proposal APIs continue to require membership in the requested group. Seeded and pre-existing festivals have no recorded owner and are read-only for uploads until an operator assigns a verified festival owner in SQLite. Organizing a group does not grant festival editing rights.

A replacement creates an immutable map ID. New pins use the current image, and old images remain available by ID. The Reunion Map offers earlier images for existing pins and identifies meetups that need to be moved to the current image. An existing saved copy keeps the images and pins from the time it was saved.

## API and SQLite

| Operation | Behavior |
| --- | --- |
| `PUT /api/v1/festivals/{festival_id}/map` | Send raw JPEG or PNG bytes with the corresponding content type. Returns the new map ID, festival ID, content type, and upload timestamp. The server validates the bytes, bounds the upload at 5 MiB and each decoded dimension at 4096 px, and normalizes EXIF orientation. |
| `GET /api/v1/festivals/{festival_id}/map` | Returns the current image with its media type and `X-Map-Id` header. Returns 204 when a festival has no map. Use `?revision={map_id}` to request an earlier image. An unknown revision returns 404. |
| `POST /api/v1/groups/{group_id}/meetups` | Accepts optional `title` and `marker` alongside the existing location and time fields. `GET` on the same path includes those fields. |
| `POST /api/v1/groups/{group_id}/meetups/{meetup_id}/proposals` | Omit `marker` to keep the pin, send `null` to remove it, or send `{"map_id":"…","x":0.25,"y":0.75}` to move it. Proposal responses contain the original and proposed pins. |

The `festival_maps` table stores the image BLOB and its content type, festival ID, uploader and creation time. Startup adds nullable `festivals.created_by`, `meetups.title`, `meetups.marker`, and `meetup_change_proposals.original_marker` and `proposed_marker` to existing SQLite databases. Marker columns contain validated JSON. A pre-existing meetup or proposal retains a null marker.

Pins are measured from the top-left of the actual aspect-fit image rectangle. Both coordinates must be finite and within 0–1 inclusive. Taps outside the image are ignored. A proposal that places a pin on a superseded image can no longer be accepted and can be replaced. Time-only and location-only proposals keep the existing pin. The final acceptance updates time, location and pin in the existing transaction, and rejection keeps the original meetup.

## Offline use

Open **Plan → Reunion Map** for the current group's saved meetups. **Save offline** refreshes group meetups and downloads the current and referenced earlier map images. The app writes the schedule, meetup fields, map IDs, media types and base64 image bytes to its existing Application Support snapshot using an atomic write. It verifies the disk contents before reporting success. If a map fails to download, the app preserves a valid previous mapped snapshot for that account or saves the available schedule with a map-unavailable notice.

After a cold launch, use **Open my saved festival** from the sign-in screen, then open **Reunion Map**. The saved copy reads the local snapshot and stays read-only. Older snapshots and snapshots with unreadable images still show the available schedule and meetup text. Signing out follows the existing snapshot deletion behavior.

## Reproduce simulator checks

Use a disposable database and simulator. Run the live integration phases on the same simulator with parallel testing disabled.

1. Set `SETSYNC_DATABASE_PATH` to a new temporary path and `SETSYNC_TOKEN_SECRET` to a test-only value. Start `python -m uvicorn backend.main:app --host 127.0.0.1 --port 18724`.
2. Run `SetSyncTests/LiveReunionMapTests/testOnlinePreparation` from the SetSync scheme. It registers two test accounts, uploads an image, creates a plan and two meetups, approves a pin move, and saves the snapshot.
3. Stop the test server and run `SetSyncTests/LiveReunionMapTests/testOfflineReopenAfterBackendStops`. The separate test launch checks that the image decodes from disk and both pins, locations and festival-local meeting times are restored.
4. To check the app manually on a device, repeat with the real create and edit forms, select and preview a photo, save the schedule, enable airplane mode, terminate the app, relaunch it and open the saved copy. Check both pins and their meetup details.
