# SetSync498

EECS 498 AI App Development — native SwiftUI festival planner foundation.

```sh
cp .env.example .env
# Set SETSYNC_TOKEN_SECRET to a random value of at least 32 characters.
./scripts/setup_backend.sh --seed
./scripts/run_backend.sh
./scripts/test_backend.sh
```

Python 3.12 required. API docs: http://127.0.0.1:8000/docs. Feature endpoints intentionally return 501. Seed lineup is fictional. Open `ios/SetSync/SetSync.xcodeproj` for the mock-first SwiftUI app.

See [setup](docs/setup.md), [architecture](docs/architecture.md), [API contract](docs/api-contract.md), [database schema](docs/database-schema.md), [agent ownership](docs/agent-ownership.md), and [integration checklist](docs/integration-checklist.md). Backend routers and tests are separated by owner; shared contracts are centralized. The original prototype and 13 acceptance criteria are not yet available.
