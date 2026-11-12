# UI branch validation — November 11, 2026

## Executed

- Built the native SwiftUI app with Xcode 27.2, Swift 6 and the iOS Simulator SDK, arm64, deployment target iOS 18. `BUILD SUCCEEDED`.
- Compiled the application and iOS XCTest bundle together with `build-for-testing`. `TEST BUILD SUCCEEDED`.
- Executed the same core XCTest suite on macOS through the Xcode Swift toolchain: 28 tests, zero failures. Covers stateful demo actions, full API error propagation, authorization, escaped queries, snake_case, empty deletes, ID-less generated preview rows, review-before-apply, user-owned personal rows, group isolation, offline persistence and mutation guard, timezones, nested overlaps, walking gaps and prototype scenarios.
- `plutil -lint` passed for project.pbxproj and Info.plist.
- `git diff --check` passed.
- Backend files and shared Python contracts were not changed.

## Commands

From repository root:

```sh
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun swift test \
  --package-path ios/SetSync --scratch-path /tmp/setsync-xcode-core-tests

DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild \
  -project ios/SetSync/SetSync.xcodeproj -scheme SetSync \
  -sdk iphonesimulator -configuration Debug \
  -derivedDataPath /tmp/setsync-ui-build ARCHS=arm64 ONLY_ACTIVE_ARCH=YES \
  SDK_STAT_CACHE_ENABLE=NO CODE_SIGNING_ALLOWED=NO build-for-testing
```

## Runtime validation still required

The installed CoreSimulator service is version 1051.55.0 while Xcode requires 1174.21.0. Xcode also reports a CoreDevice plugin mismatch. App and XCTest compilation succeeded despite those local service warnings; simulator launch, screenshots, touch interaction, VoiceOver and Dynamic Type visual review could not be verified here. Initialize/update the Xcode simulator components on a configured Mac, then run on an iPhone 16 simulator. No claim of simulator execution or visual QA is made.

Real provider credentials and a fully integrated backend were not available. API mode is wired to the planned contract; real end-to-end authentication, Spotify OAuth and AI responses still require backend deployment/configuration. Explicit integration gaps are in UI-IMPLEMENTATION.md. Proposal voting is now implemented through the persisted meetup proposal extension (see docs/meetup-proposals.md); selected meetup recipients remain unsupported.

## Manual walkthrough

1. Run **SetSync Demo**. Confirm the Demo label and fictional festival location. Open Lineup → Nova, set Must See, undo and clear; search Echo and inspect both sets. Change day/stage/Must See filters.
2. Group → account → Demo starting point → No plan yet. Plan → Describe → type dinner request → interpret → review/edit duration and window → Generate options → browse with arrows → explain → review → apply as organizer.
3. Mine → Nova event chevron → red Remove → review/save, then use the bottom + to add Echo at 7 pm and review/save. Switch to Group and confirm it still includes Nova. Use Group plans to rename/activate another saved plan.
4. New meetup: select Fountain east, 8 pm → review → share. Open all group meetups and reply Going/Maybe/Can’t go. Review a persisted proposal and reject it; confirm the original meetup survives refresh.
5. Save offline → account → Open saved copy. Check read-only lineup, next set, meetup details and saved timestamp. Reconnect; on a cold launch, sign in to sync. API mode also switches to read-only on detected connection loss.
6. Account → Demo starting point → No groups yet. Create Forest Crew, choose the festival, Edit members, stage removing Daniel and inviting friends, then Confirm changes. In live mode use registered friend UUIDs.
7. Festival data → Add performance, choose Nova and a stage, select Friday, set start/end, save; edit and delete with confirmation.
8. Spotify demo → review top five → apply only unrated artists. Live mode uses the system secure authorization browser and server callback.
9. Choose Walking problem and Overlapping sets demo starting points. Review fixes, inspect the consequences, and save only to your plan. Confirm no overlaps remain and group attendance is preserved.
10. Run **SetSync** against the integrated backend. Test real sign-in/registration, refresh failures, permissions, selection changes and all write responses. A 501 or network error must remain visible; no demo content may replace it.
