# Spotify imports: app feature


Open **Lineup → Spotify artists** to see your saved imported collection, including artists outside the selected festival. The collection is stored per SetSync account and survives reopening the sheet or app. Loading top artists is a preview; only pressing Import adds them to this collection. GET `/api/v1/spotify/imported` returns the current user's saved collection without contacting Spotify.

The review includes up to 50 top artists and reports the festival match count. Existing priorities remain unchanged by default. Enable **Replace my existing priorities for matched artists** to review and explicitly overwrite them. Successful preference writes update the lineup immediately. Importing artist metadata never creates festival performances or automatically regenerates a plan; the fictional seed still needs actual festival performance data to match real listening history.

Restart the updated backend to apply the additive collection table migration before running the updated app. Imports made before this version have no user ownership record; import again to add them to the saved collection.

## Persistence contract

Imported artists belong to the signed-in SetSync account and are stored in SQLite, rather than only in the Spotify sheet state. Reopening the sheet, relaunching the app, restarting the backend, or reconnecting Spotify must retain the saved collection when using the same database and SetSync account. Repeated imports are additive and deduplicated; loading a different top-artists preview must not replace or clear the collection.

Reading saved imports does not require a valid Spotify connection and makes no provider request. Revoking or resetting Spotify authorization does not delete imported artists. A database reset or explicit deletion of collection records does remove them. Existing festival priorities stay unchanged unless the user explicitly chooses to replace matched priorities.

## Separate demo setup

The optional Mac preauthorization helper and recording steps live in [spotify-preauthorization.md](spotify-preauthorization.md). They are demo support; they are not required for persistence and do not define the app’s import lifecycle. Normal token refresh and secure storage continue to support authorized API access.
