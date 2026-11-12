# Pre-authorize Spotify before the video

This is a real connected account, not a dummy account or invented access token. The owner authorizes once on the Mac; the phone reuses the encrypted Spotify connection for the same SetSync user. Spotify calls during the recording are live. Internet access to Spotify is required, although FastAPI and SQLite stay local.

## Before recording

1. Start the backend normally with a stable `SETSYNC_TOKEN_SECRET` of at least 32 characters. Keep the same SQLite file and secret between setup and recording. Use the Spotify application that your group controls (`SETSYNC_SPOTIFY_CLIENT_ID` in backend/festivals.py).
2. In that Spotify app's dashboard, register exactly `http://127.0.0.1:8000/api/v1/spotify/callback`. Use that same value for `SETSYNC_SPOTIFY_REDIRECT_URI` on the backend. Do not use `localhost` in the registered redirect. Add the Spotify demo user to the app's development-mode allowlist. The Spotify app owner needs Premium under current development-mode rules.
3. On the Mac, while the backend is running, execute:

   ```sh
   .venv/bin/python scripts/preconnect_spotify.py --email alex@example.com
   ```

   Replace the email with the existing SetSync account you will use on the phone. The helper securely prompts for the **SetSync password**, opens Spotify consent in the Mac browser when needed, waits for the callback, then verifies a live `/spotify/artists` request. The seeded Alex account's password is `demo-password` if your group used the original seed unchanged. Spotify credentials are entered only in Spotify's browser page.
4. The callback stores encrypted provider tokens in `spotify_connections`, bound to that SetSync user. Do not change the backend client ID/secret configuration, database, or token-encryption secret after authorization. No tokens are committed to Git or copied into Swift.
5. Sign into the same SetSync user in the phone app, using your existing connection to the Mac backend. Open Spotify and choose **Load from Spotify**. Existing authorization is reused instead of starting another browser login.

If tokens were revoked or you need a different Spotify account:

```sh
.venv/bin/python scripts/preconnect_spotify.py --email alex@example.com --reconnect
```

This workflow intentionally keeps the default loopback callback for Mac browser authorization. It does not change phone networking, device signing, or the separate native OAuth callback configuration. The Mac browser must reach the same backend process that generated OAuth state; do not restart it during consent.

## What to show in the recording

- The phone loads the real account's top artist information. Artists that are absent from the fictional festival are still displayed and can be imported as artist data; they are explicitly labeled as not in the lineup.
- Only confirmed festival matches receive a group artist priority. Their preference uses the festival's internal artist UUID, not a newly imported provider record's UUID. Existing manual priorities are preserved.
- The import action sends `POST /api/v1/spotify/import` and the backend retrieves those selected artists from Spotify.
- The backend terminal shows both app API access logs and safe provider logs such as `Spotify Web API GET /me/top/artists -> 200` and `Spotify Web API GET /artists/<public-id> -> 200`. These provider lines are emitted after actual HTTP responses, not generated demo messages. Tokens and authorization headers are never logged by this instrumentation.

## API and implementation details

`GET /api/v1/spotify/status` requires the current user's bearer token and returns only `{"connected": true|false}`. It reports reusable stored authorization (unexpired access token or a refreshable connection), not a guarantee that consent has not been revoked. A subsequent artist request performs the actual live provider check and propagates failures. Expired access tokens continue to refresh using the existing backend refresh-token flow.

Recommendations now match only the connected account's returned listening data to festival artists. Optional `festival_id` scopes matches to the selected festival. Matching responses preserve the original festival artist ID and include its matched Spotify ID, so the frontend can safely store artist preferences. Downloaded artist records can be imported even when no festival matches exist.

## Validation

Backend tests cover saved/expired/missing/user-scoped status, live-provider request logging without credentials, account-specific festival matching, and the helper's consent/reuse paths with mocked transport. Swift tests cover provider-to-festival ID mapping and rejection of false matches. These automated tests do not authorize a real Spotify account. A real consent and phone rehearsal still require the account owner and your running backend.

## Import results in the app

Open **Lineup → Spotify artists** to see your saved imported collection, including artists outside the selected festival. The collection is stored per SetSync account and survives reopening the sheet or app. Loading top artists is a preview; only pressing Import adds them to this collection. GET `/api/v1/spotify/imported` returns the current user's saved collection without contacting Spotify.

The review includes up to 50 top artists and reports the festival match count. Existing priorities remain unchanged by default. Enable **Replace my existing priorities for matched artists** to review and explicitly overwrite them. Successful preference writes update the lineup immediately. Importing artist metadata never creates festival performances or automatically regenerates a plan; the fictional seed still needs actual festival performance data to match real listening history.

Restart the updated backend to apply the additive collection table migration before running the updated app. Imports made before this version have no user ownership record; import again to add them to the saved collection.
