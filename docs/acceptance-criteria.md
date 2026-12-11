# Acceptance criteria and implementation evidence

The [Trello export](https://trello.com/b/ifV0Sxkp/setsync498) lists 13 skeletal and 10 MVP feature cards in the completed columns. Completion reflects the status recorded on the board.

## Skeletal Product Completed

### [#1 Enable Group Feature: Create Groups](https://trello.com/c/PRoaEcfm)

**Trello assignee:** Eshaan Nair

**Scenario: Create a group**

GIVEN a user exists in the database

WHEN the user creates a new group

THEN the group is stored in the database

AND the user is assigned as the group creator

**Frontend Code:**

- [Enter a group name, select a festival, and submit creation](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Group/GroupView.swift#L70-L87)
- [POST the group and select the returned group](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L141-L145)

**Backend Code:**

- [POST groups: store the group, assign its creator, and add initial membership](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L58-L67)

### [#5 Enable Group Feature: Manage Group Invitations](https://trello.com/c/9QXtwgsp)

**Trello assignee:** Eshaan Nair

**Scenario: Manage group invitations**

GIVEN a group exists

WHEN the creator sends an invitation to another user

THEN the invitation is stored in the database

AND the invited user can accept or reject the invitation

**Frontend Code:**

- [Stage invitations and confirm sending them](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Group/GroupView.swift#L121-L134)
- [POST invitations and retain the saved records](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L146-L153)
- [Display received invitations with Accept and Decline actions](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Group/GroupView.swift#L47-L59)
- [Submit the recipient’s response and refresh membership](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L154-L158)

**Backend Code:**

- [POST group invitations: validate recipient and duplicates, then persist](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L89-L102)
- [GET invitations addressed to the authenticated user](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L105-L107)
- [Persist the response and add membership on acceptance](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L110-L124)
- [Expose separate POST accept and reject endpoints](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L127-L134)

### [#6 Enable Group Feature: Remove group member](https://trello.com/c/4X3WK1io)

**Trello assignee:** Eshaan Nair

**Scenario: Remove group member**

GIVEN a group contains multiple members

WHEN the group creator removes a member

THEN the member is removed from the group's member list

**Frontend Code:**

- [Stage member removal and allow Undo](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Group/GroupView.swift#L99-L113)
- [Confirm staged membership changes](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/UXWorkflows.swift#L72-L84)
- [DELETE the membership and remove it from displayed state](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L159-L163)

**Backend Code:**

- [Require group-creator authorization](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/dependencies.py#L29-L32)
- [DELETE group member: prevent creator removal and delete membership](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/groups.py#L80-L86)

### [#2 User Manual Festival Input/Edit: Add festival performances](https://trello.com/c/rBvkQUXt)

**Trello assignee:** Abhinav Ramanathan

**Scenario: Add festival performances**

GIVEN a festival exists in the database

WHEN a user adds a performance with an artist, time, and stage

THEN the performance is stored in the database

AND it is associated with the correct festival

**Frontend Code:**

- [Enter performance times in the festival’s timezone and submit Save](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Festival/FestivalDataView.swift#L42-L53)
- [POST a new performance under the selected festival](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L198-L201)

**Backend Code:**

- [Validate artist, festival-specific stage, and timezone-aware performance times](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L151-L157)
- [POST festival performance: insert and associate it with the requested festival](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L185-L191)

### [#8 User Manual Festival Input/Edit: Search festival performances](https://trello.com/c/yrIilYxB)

**Trello assignee:** Abhinav Ramanathan

**Scenario: Search festival performances**

GIVEN at least one sample festival exists with artists, set times, and available stage locations

WHEN a user searches by location, date, or name

THEN the system returns matching festival performances

**Frontend Code:**

- [Filter matching performances by festival-local day, stage, and priority](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L11-L14)
- [Render matching artists with stage names and performance times](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L35-L45)
- [GET search results with query and festival scope; handle cancellation and errors](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L49-L61)
- [Calculate festival-local dates across UTC midnight](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/PlanningModels.swift#L66-L72)

**Backend Code:**

- [GET performance search: query names, locations, and stored dates with optional festival scope](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L194-L206)

### [#7 User Manual Festival Input/Edit: Update or delete festival performances](https://trello.com/c/xGjJy296)

**Trello assignee:** Abhinav Ramanathan

**Scenario: Update or delete festival performances**

GIVEN a festival performance exists

WHEN a user updates or deletes the performance

THEN the database reflects the requested change

**Frontend Code:**

- [Initialize an edit form with the existing performance’s IDs and times](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Festival/FestivalDataView.swift#L54-L54)
- [Open published-performance editing or confirm deletion](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Festival/FestivalDataView.swift#L79-L88)
- [PATCH an existing performance with edited values](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L196-L197)
- [DELETE a performance and remove it from displayed state](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L204-L207)

**Backend Code:**

- [PATCH performance: validate and persist edited artist, stage, or times](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L209-L218)
- [DELETE the selected persisted performance](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L221-L225)

### [#9 Collect artist preferences](https://trello.com/c/w3of3q1N)

**Trello assignee:** Abhinav Ramanathan

**Scenario: Import artist preferences**

GIVEN a user has connected their Spotify account

WHEN the user requests their artist data

THEN the system retrieves available artist data from Spotify

AND stores the relevant artist information

**Frontend Code:**

- [Retrieve the connected account’s Spotify top artists](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L119-L120)
- [POST selected provider IDs and merge returned artists into the saved collection](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L74-L83)
- [Reload saved imports independently of Spotify authorization status](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L94-L103)
- [Display the account’s saved imported artist collection](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L42-L47)

**Backend Code:**

- [GET Spotify artists: fetch and synchronize top-artist metadata](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L308-L311)
- [POST Spotify import: retrieve provider details and persist user-owned imports](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L321-L337)
- [Insert or update artist names and Spotify identifiers](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L116-L130)
- [GET imported artists: retrieve only the current user’s saved collection](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L314-L318)
- [Store deduplicated user–artist ownership records](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/schema.sql#L70-L75)

### [#10 Manage Artist Preferences: Store artist priorities](https://trello.com/c/pzsYN4D3)

**Trello assignee:** Taiki Kobayashi

**Scenario: Store artist priorities**

GIVEN a user belongs to a festival group

WHEN the user assigns a priority to an artist

THEN the preference is stored in the database

AND it is associated with the correct user and group

**Frontend Code:**

- [Collect the artist priority selected by the user](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L77-L81)
- [PUT the priority and retain the returned preference](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L164-L169)

**Backend Code:**

- [Validate the supported priority values](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/schemas.py#L48-L49)
- [Validate that the artist performs at the group’s festival](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L235-L241)
- [PUT preference: identify the user/group/artist record](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L251-L255)
- [INSERT branch: persist a new preference and return the stored row](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L258-L260)

### [#16 Import from Spotify](https://trello.com/c/Unz4WZj6)

**Trello assignee:** Taiki Kobayashi

**Scenario: Import from Spotify**

GIVEN a user has connected their Spotify account

WHEN the user looks for artists to add to the schedule

THEN the system retrieves available artist data from Spotify

AND recommends artists based on user’s taste

**Frontend Code:**

- [Review festival matches and choose whether existing priorities may be replaced](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L58-L70)
- [Request festival recommendations and prepare suggested priorities](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L121-L129)
- [Map Spotify artists to confirmed festival artist IDs](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/SpotifyMatching.swift#L5-L13)
- [Apply reviewed festival preferences and display the import result](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Spotify/SpotifyView.swift#L84-L88)

**Backend Code:**

- [GET Spotify recommendations: retrieve current-user listening data and scope matching to the festival](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L340-L354)
- [Match by provider ID or artist name and return festival artist IDs](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/festivals.py#L355-L361)

### [#11 Create a group schedule](https://trello.com/c/RGtRx7SS)

**Trello assignee:** Bridget Lin

**Scenario: Create a group schedule**

GIVEN a group exists in the database

WHEN the group creator creates a schedule

THEN the schedule is stored in the database

AND it is associated with the correct group

**Frontend Code:**

- [Enter a schedule name and submit creation](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Plan/PlanView.swift#L92-L96)
- [Create and activate a schedule for the selected group](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L219-L224)

**Backend Code:**

- [POST group schedules: persist the schedule with group and creator IDs](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling.py#L101-L107)
- [PATCH schedule: enforce activation permissions and persist metadata](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling.py#L121-L137)

### [#17 Multi-User Preference Matching](https://trello.com/c/OR3i3yQ4)

**Trello assignee:** Bridget Lin

**Scenario: Multi-User Preference Matching**

GIVEN a group exists in the database

WHEN the group has no schedule

THEN multiple schedules are generated

AND it balances individual preferences and togetherness

**Frontend Code:**

- [Generate alternatives when the group has no active schedule](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Plan/PlanView.swift#L34-L40)
- [Display matched options, must-see coverage, togetherness, and agendas](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Planning/ScheduleOptionsView.swift#L37-L50)

**Backend Code:**

- [Load members, preferences, performances, constraints, and festival timezone](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling_engine.py#L667-L683)
- [Coordinate each member’s choices using preferences and friends’ attendance](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling_engine.py#L436-L462)
- [Construct balanced, must-see, and togetherness strategies](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling_engine.py#L465-L472)
- [Measure coverage, shared attendance, fairness, and preference points](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling_engine.py#L582-L590)
- [POST generate-options: generate and persist group alternatives](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/scheduling.py#L143-L148)

### [#18 AI-Assisted Schedule Generation](https://trello.com/c/OXF3JSQz)

**Trello assignee:** Haoshen Shen

**Scenario: AI-Assisted Schedule Generation**

GIVEN a group and their schedule exists in the database

WHEN the group wants to edit their schedule

THEN suggest other schedule options based on user preferences and constraints

**Frontend Code:**

- [Enter a recommendation request and submit Suggest schedules](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Planning/DescribeRequestView.swift#L96-L100)
- [Select the AI suggestion endpoint when request text is supplied](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L209-L212)
- [Render suggested times and dates in the festival’s timezone](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/PlanningModels.swift#L55-L65)

**Backend Code:**

- [POST suggest-schedules: interpret and validate the request](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai.py#L122-L130)
- [Load group planning context, including festival timezone and saved constraints](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai_scheduling.py#L32-L54)
- [Read the existing active schedule and its items](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai_scheduling.py#L57-L63)
- [Add request constraints, invoke the shared engine, and persist suggested options](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai.py#L131-L140)

### [#19 Natural Language User Requests](https://trello.com/c/kfO8S4Sx)

**Trello assignee:** Haoshen Shen

**Scenario: Natural Language User Requests**

GIVEN a group exists in the database

WHEN the group enters constraints in natural language

THEN convert the natural language into structured scheduling constraints

**Frontend Code:**

- [Enter natural-language constraints and request interpretation](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Planning/DescribeRequestView.swift#L10-L27)
- [POST the text to the selected group’s parse-request endpoint](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/State/AppStore.swift#L237-L239)
- [Display the interpreted constraint fields for review and correction](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/ios/SetSync/SetSync/Views/Planning/DescribeRequestView.swift#L43-L53)

**Backend Code:**

- [Select the configured LLM or explicitly labeled keyword parser](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai.py#L61-L71)
- [POST parse-request: return structured festival-specific constraints without saving them](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai.py#L74-L87)
- [Interpret clock times in the festival’s timezone](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai_parser.py#L89-L96)
- [Ground parsed drafts and validate structured constraints](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai_parser.py#L121-L132)
- [Validate dates in the festival’s local timezone](https://github.com/abhinav03ram/SetSync498/blob/84877d0b3177bf082e63ba7163cb9cccf6462a67/backend/ai_constraints.py#L111-L118)

## MVP Completed

### [#21 View Lineup Information](https://trello.com/c/A8WDuVh5)

**Trello assignee:** Taiki Kobayashi

Acceptance Criterion:

WHEN: a user opens the festival lineup.

THEN: the app displays the artists, stage locations, and performance start and end times, matching the saved festival information.

**Backend Code**

- [Load the published lineup and performances added by the group](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/festivals.py#L371-L376)

**Frontend Code**

- [Display the artist, stage, and set times](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L109-L126)

### [#24 Offline Schedule and Reunion Map](https://trello.com/c/UTsvWS5V)

**Trello assignee:** Abhinav Ramanathan

Acceptance Criterion:

WHEN: a user saves a schedule with reunion locations and times, then loses internet access or enables airplane mode.

THEN: the user can reopen the saved schedule and view a locally available map showing the saved reunion locations and their associated meeting times without an internet connection.

**Frontend Code**

- [Save the schedule, meetups, and map images on the device](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/State/AppStore.swift#L520-L541)
- [Reopen the saved copy from device storage](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/State/AppStore.swift#L558-L568)
- [Show the saved map, meetup locations, and times](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Planning/ReunionMapView.swift#L27-L64)

### [#22 Search and Filter](https://trello.com/c/4L6iu7V8)

**Trello assignee:** Eshaan Nair

Acceptance Criterion:

WHEN: a user searches for an artist or filters performances by stage, time, or location.

THEN: the app displays only performances matching all active search and filter criteria. Clearing the search and filters restores the full lineup. If no performances match, the app displays a no-results message.

**Backend Code**

- [Search performances in the selected festival and group](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/festivals.py#L352-L368)

**Frontend Code**

- [Apply the active filters together](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Lineup/LineupFilters.swift#L3-L22)
- [Show the no-results message and clear the search and filters](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Lineup/LineupView.swift#L53-L55)

### [#23 Create Individual Schedule](https://trello.com/c/y26f4Fi7)

**Trello assignee:** Abhinav Ramanathan

Acceptance Criterion:

WHEN: a group member creates an individual schedule from the group plan and saves personal changes.

THEN: the individual schedule initially contains the group’s planned performances and breaks, allows the member to add, remove, or replace entries, and retains those changes when reopened. Personal changes reflects in the group schedule.

**Backend Code**

- [Load the member’s inherited entries or private saved copy](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling.py#L107-L125)
- [Create the private copy and save entries under the member’s account](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling.py#L642-L648)

### [#29 Modify Schedules](https://trello.com/c/oTz2QwPp)

**Trello assignee:** Eshaan Nair

Acceptance Criterion:

WHEN: a user adds, removes, or replaces a performance or break in an existing schedule and saves their changes.

THEN: the updated schedule retains those changes when reopened, and the revision history records what changed and when.

**Backend Code**

- [Save organizer edits and record the group revision](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling.py#L524-L578)
- [Record personal edits and their save time](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling.py#L649-L657)

**Frontend Code**

- [Display revision history and the entries that changed](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Plan/PlanView.swift#L217-L263)

### [#25 Optimization Algorithm #1](https://trello.com/c/XC8W1Xrs)

**Trello assignee:** Bridget Lin

Acceptance Criterion:

WHEN: the group generates schedule options using saved artist preferences, break requirements, and scheduling constraints.

THEN: when at least two feasible schedules exist, the app produces at least two distinct options ranked by the algorithm’s preference score. Each option satisfies the hard constraints, includes required breaks, and avoids impossible performance overlaps or travel transitions. If fewer than two feasible options exist, the app displays the available options and explains the limitation.

**Backend Code**

- [Discard duplicate and infeasible candidates](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L694-L709)
- [Try a second option while preserving required artists](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L657-L668)
- [Add an explanation when only one option is found](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L713-L714)

**Frontend Code**

- [Show the option count and let the user compare options](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Planning/ScheduleOptionsView.swift#L56-L69)

### [#27 Conflict Explanation and Recommendations](https://trello.com/c/CjIkVw4T)

**Trello assignee:** Haoshen Shen

Acceptance Criterion:

WHEN: selected performances overlap or leave insufficient time to walk between stages.

THEN: the app identifies the affected performances, explains the conflict using their scheduled times and locations, and recommends an available alternative performance or scheduled time that resolves the conflict. If no suitable alternative exists, the app clearly states this.

**Backend Code:**

- [POST explain-conflict: explain the selected performances](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai.py#L70-L74)
- [Detect overlapping sets and explain them with their stages and times](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai_explain.py#L42-L44)
- [Detect a stage change and report the minutes left to walk](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai_explain.py#L45-L46)
- [Recommend an alternative set that resolves the conflict](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai_explain.py#L13-L21)
- [State clearly when no suitable alternative exists](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai_explain.py#L22)

### [#26 Optimization Algorithm #2](https://trello.com/c/4eMRYbbD)

**Trello assignee:** Bridget Lin

Acceptance Criterion:

WHEN: a user changes artist preferences and regenerates the schedule with natural language constraints

THEN: the algorithm evaluates schedules using the updated preferences and the selected objective while preserving hard constraints. Between feasible schedules with equal preference scores, it ranks the schedule with fewer stage changes higher.

**Backend Code**

- [Read the latest saved preferences and constraints](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L732-L738)
- [Use the selected goal to choose the strategy](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L687-L693)
- [Rank by preference score and use stage changes to break ties](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L641-L644)

**Frontend Code**

- [Choose and save the group’s goal](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Planning/DescribeRequestView.swift#L85-L86)
- [Prompt the user to regenerate after preferences change](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Planning/ScheduleOptionsView.swift#L23-L48)

### [#28 Combine AI + Optimization](https://trello.com/c/yyNAG7vr)

**Trello assignee:** Haoshen Shen

Acceptance Criterion:

WHEN: a user requests a schedule adjustment in natural language and confirms the preferences or constraints interpreted by the AI.

THEN: the optimizer uses those confirmed inputs to generate a revised schedule and the LLM explains the resulting changes. The LLM can repeat this process to refine the schedule further based on other constraints to get the schedule with the most constraints satisfied. If the request cannot be satisfied, the app explains the conflict rather than presenting an invalid schedule.

**Backend Code:**

- [Repeat the refinement for up to two rounds while tradeoffs remain](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai.py#L254-L257)
- [The LLM proposes a constraint and the optimizer runs again](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai.py#L261-L270)
- [Select the option that satisfies the most constraints](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai.py#L246-L248)
- [The LLM explains what the constraints changed in each option](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai.py#L288-L293)
- [Explain a request that cannot be satisfied instead of returning options](https://github.com/abhinav03ram/SetSync498/blob/24d3b96a6439737909287840cacdf609285f004d/backend/ai_explain.py#L97-L99)

### [#30 Rest & Pacing Optimization](https://trello.com/c/q55ZXWHB)

**Trello assignee:** Taiki Kobayashi

Acceptance Criterion:

WHEN: a user generates a schedule with requested rest durations and available walking times between stages.

THEN: the app automatically places breaks meeting the requested rest durations and allows sufficient walking time between performances without counting walking as rest. If these requirements cannot be satisfied, the app explains the conflict.

**Backend Code**

- **Rest:** [Find and reserve a break of the requested length inside its time window](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L390-L425)
- **Pacing:** [Check the walk between stages and whether the member can still attend enough of the next set](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L321-L331)
- **Separate time for each:** [Reserve walking time before looking for a break](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/backend/scheduling_engine.py#L380-L387)

**Frontend Code**

- [Set the walking estimate used for planning](https://github.com/abhinav03ram/SetSync498/blob/24d3b96/ios/SetSync/SetSync/Views/Planning/DescribeRequestView.swift#L80-L83)

## Archived feature cards

### [#20 Collect Artist Preferences](https://trello.com/c/Zq0WbTie)

**Trello list:** Project Backlog

**Trello assignee:** Eshaan Nair

Acceptance Criterion:

WHEN: a user connects their Spotify account and imports their artist preferences.

THEN: the app retrieves artist preference data through the Spotify API and saves it to the correct user’s profile. The saved preferences remain available when the user reopens the app. If the import fails, the app displays an error and allows the user to retry without deleting previously saved preferences.
