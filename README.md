# UM EECS 498-002 F26 SetSync

| **Video** | **Wiki** | **Agile** |
|:-----:|:----:|:-----:|
| [<img src="https://eecs441.eecs.umich.edu/img/admin/video.png" alt="Video">][video] | [<img src="https://eecs441.eecs.umich.edu/img/admin/wiki.png" alt="Wiki">][wiki] | [<img src="https://eecs441.eecs.umich.edu/img/admin/trello.png" alt="Agile">][agile] |

![SetSync elevator pitch showing the My Plan and Group Plan festival schedules](assets/elevator-pitch.png)

![Meet the SetSync team and see each member’s project focus](assets/team.png)

# SetSync

SetSync is a native iOS festival planner that helps friends build shared and personal schedules around their favorite artists, set times, stage walks, and breaks.

[Final presentation slides](https://docs.google.com/presentation/d/1Rw-PVQQVDBweUSanBe2Q36ncSoa9DD4nDyin1NeP2h4/edit?usp=sharing)

## Quick Start

The **SetSync Demo** scheme runs a fictional festival on an iPhone simulator without a backend or API keys. Use macOS with Xcode and the iOS 18 SDK or newer.

```sh
git clone https://github.com/abhinav03ram/SetSync498.git
cd SetSync498
open ios/SetSync/SetSync.xcodeproj
```

Select **SetSync Demo**, choose an iPhone simulator, and press **Command-R**. See the [installation guide](docs/setup.md#quick-start) for device setup.

## Overview

Friends join a festival group, browse the lineup, and mark which artists they want to see. SetSync generates schedule options based on those preferences and the group’s constraints. Each member can keep a personal plan and save a copy with meetup locations for offline use.

## Key Features

- **Festival lineups and groups.** Add or edit performances, search and filter by stage or time, invite friends, and manage group membership.
- **Artist preferences.** Set priorities for artists and use Spotify listening data to find matches in the festival lineup.
- **Shared and personal schedules.** Generate group options, edit individual plans, and review schedule revision history.
- **Optimization and AI assistance.** Compare options that account for rest breaks and walking time. Enter constraints in plain language, review the interpreted request, and get explanations and suggested alternatives when sets conflict.
- **Offline schedule and reunion map.** Save a schedule, meetup times, and map data to reopen on the device without a connection.

## Architecture

| Layer | Implementation |
| --- | --- |
| iOS app | SwiftUI views for lineups, groups, plans, and maps. The demo scheme uses local sample data. |
| Backend | Python 3.12 and FastAPI expose the API for accounts, groups, festivals, and schedules. SQLite stores application data. |
| Scheduling | The optimizer ranks feasible schedules using artist priorities and planning constraints. AI assistance interprets requests and explains scheduling changes. |
| Integrations | The local backend can connect to Spotify and an AI provider when credentials are configured. |

## Local Backend Setup

Use the backend when you want to exercise the API-backed flows. From the repository root, install Python 3.12 and copy the environment template.

```sh
cp .env.example .env
```

Set `SETSYNC_TOKEN_SECRET` in `.env` to a random value of at least 32 characters. Add Spotify or AI credentials for the integrations you plan to try. Then run:

```sh
./scripts/setup_backend.sh --seed
./scripts/run_backend.sh
```

Open the [local API documentation](http://127.0.0.1:8000/docs) after the server starts. For the iOS simulator, use the **SetSync** scheme with the `--api` launch argument. The local API base URL is `http://127.0.0.1:8000`. See [local backend setup](docs/setup.md#local-backend-optional) for scheme configuration. No hosted backend is currently deployed.

## Team

| Name | GitHub |
| --- | --- |
| Abhinav Ramanathan | [abhinav03ram](https://github.com/abhinav03ram) |
| Eshaan Nair | [eshaann](https://github.com/eshaann) |
| Haoshen Shen | [keeeevinShen](https://github.com/keeeevinShen) |
| Bridget Lin | [linbridget](https://github.com/linbridget) |
| Taiki Kobayashi | [taikikob](https://github.com/taikikob) |

## Project Video

[Watch the SetSync project video][video]

## Documentation

- [Team roster and feature ownership](docs/team-roster.md)
- [Acceptance criteria and implementation links](docs/acceptance-criteria.md)
- [Architecture](docs/architecture.md)
- [API contract](docs/api-contract.md)
- [Database schema](docs/database-schema.md)
- [Scheduling](docs/scheduling.md)
- [AI integration](docs/ai.md)

[video]: https://youtu.be/2Z9MvhTX5cA
[wiki]: https://github.com/abhinav03ram/SetSync498/wiki
[agile]: https://trello.com/b/ifV0Sxkp/setsync498
