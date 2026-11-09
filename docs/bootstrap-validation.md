# Bootstrap validation

Validated locally on November 9, 2026:

- Installed backend requirements in .venv.
- Python 3.14.3: 17 tests passed, 4 explicitly pending feature tests skipped.
- All 47 feature operations registered; valid requests return 501. 38 OpenAPI paths including health; no duplicate method/path registrations.
- Fresh SQLite initialization and two seed executions succeeded; idempotency, foreign keys, transactions and 16 tables tested.
- Auth password hashing, verification, token tampering/expiry and group permissions tested.
- FastAPI imported through TestClient and health returned 200.
- Xcode project passed plutil syntax validation; shared Swift models/client/repositories passed Swift 6 type checking; SwiftUI files passed syntax parsing.
- Shell scripts passed bash -n; git diff --check passed.

Limitations: Python 3.12 is not installed here, so exact target-version validation remains required. Full Xcode and iOS SDK are absent, so simulator build, SwiftUI type checking against iOS and XCTest execution remain required. Run `xcodebuild -project ios/SetSync/SetSync.xcodeproj -scheme SetSync -destination 'platform=iOS Simulator,name=iPhone 16' test` on a configured Mac. A dependency warning reports TestClient's httpx deprecation; tests still pass. Original HTML/storyboard and 13 acceptance criteria were not supplied. Provider integrations and all feature business logic intentionally remain 501. Deployment configuration is prepared but not deployed.
