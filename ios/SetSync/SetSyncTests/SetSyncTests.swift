import XCTest
@testable import SetSync

final class SetSyncTests: XCTestCase {
    func testSnakeCaseDecodingAndOptionalEnrichment() throws {
        let json = #"{"id":"1","festival_id":"2","artist_id":"3","stage_id":"4","start_time":"2026-11-14T17:00:00-05:00","end_time":"2026-11-14T17:45:00-05:00"}"#
        let performance = try APIClient.decoder().decode(Performance.self, from: Data(json.utf8))
        XCTAssertEqual(performance.artistId, "3")
        XCTAssertNil(performance.artistName)
        let enriched = json.replacingOccurrences(of: "\"id\":\"1\"", with: "\"artist_name\":\"Nova\",\"id\":\"1\"")
        XCTAssertEqual(try APIClient.decoder().decode(Performance.self, from: Data(enriched.utf8)).artistName, "Nova")
    }
    func testSnakeCaseEncoding() throws {
        let body = PersonalScheduleRequest(items: [ScheduleItem(id: "1", scheduleId: "2", performanceId: "3", userId: "4", itemType: "performance", startTime: "start", endTime: "end")])
        let dict = try XCTUnwrap(JSONSerialization.jsonObject(with: APIClient.encode(body)) as? [String: Any])
        let item = try XCTUnwrap((dict["items"] as? [[String: Any]])?.first)
        XCTAssertEqual(item["schedule_id"] as? String, "2")
        XCTAssertNil(item["scheduleId"])
    }
    func testDemoPreferencePersistsAcrossReads() async throws {
        let repository = MockRepository()
        let saved: ArtistPreference = try await repository.execute(try .write("groups/\(DemoFixture.groupID)/preferences/\(DemoFixture.id(30))", method: "PUT", ArtistPreferenceRequest(priority: "must_see")))
        let preferences: [ArtistPreference] = try await repository.execute(APIRequest("groups/\(DemoFixture.groupID)/preferences"))
        XCTAssertTrue(preferences.contains { $0.id == saved.id && $0.priority == "must_see" })
        let _: EmptyResponse = try await repository.execute(APIRequest("groups/\(DemoFixture.groupID)/preferences/\(DemoFixture.id(30))", method: "DELETE"))
        let after: [ArtistPreference] = try await repository.execute(APIRequest("groups/\(DemoFixture.groupID)/preferences"))
        XCTAssertFalse(after.contains { $0.artistId == DemoFixture.id(30) })
    }
    @MainActor func testPersonalChangesDoNotMutateGroupPlan() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        // JSONEncoder's key order is not guaranteed between encodes; sort keys so only real changes differ.
        let encoder = JSONEncoder(); encoder.outputFormatting = .sortedKeys
        let groupBefore = try encoder.encode(store.groupItems)
        let nova = DemoFixture.id(40)
        let echo = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(44) })
        let changed = store.personalItems.filter { $0.performanceId != nova } + [store.item(for: echo)]
        try await store.savePersonal(changed)
        XCTAssertFalse(store.personalItems.contains { $0.performanceId == nova })
        XCTAssertTrue(store.personalItems.contains { $0.performanceId == echo.id })
        try await store.loadSelection()
        XCTAssertEqual(try encoder.encode(store.groupItems), groupBefore)
        XCTAssertTrue(store.personalItems.contains { $0.performanceId == echo.id })
    }
    @MainActor func testOfflineRoundTripAndMutationGuard() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appendingPathComponent("snapshot.json")
        let store = AppStore(repository: MockRepository(), cacheURL: url)
        await store.start(); try await store.saveOffline()
        let restored = AppStore(repository: MockRepository(), cacheURL: url)
        try restored.openSavedCopy()
        XCTAssertTrue(restored.offline)
        XCTAssertEqual(restored.group?.name, "Forest Crew")
        XCTAssertEqual(restored.performances.count, 8)
        XCTAssertNotNil(restored.savedAt)
        do { try await restored.setPriority(DemoFixture.id(30), .mustSee); XCTFail("Offline mutation should fail") } catch {}
        let contents = try String(contentsOf: url, encoding: .utf8)
        XCTAssertFalse(contents.contains("access_token"))
        XCTAssertFalse(contents.contains("demo-session"))
        await restored.signOut()
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }
    @MainActor func testTimingDetectsOverlapAndWalkingGap() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let nova = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(40) })
        let echo = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(41) })
        let lumen = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(42) })
        let vale = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(43) })
        let overlap = AppStore.issues(items: [store.item(for: nova), store.item(for: echo)], performances: store.performances, walkMinutes: 15)
        XCTAssertEqual(overlap.count, 1); XCTAssertTrue(overlap[0].overlap)
        let walking = AppStore.issues(items: [store.item(for: lumen), store.item(for: vale)], performances: store.performances, walkMinutes: 15)
        XCTAssertEqual(walking.count, 1); XCTAssertFalse(walking[0].overlap); XCTAssertEqual(walking[0].availableMinutes, 5)
    }
    @MainActor func testGeneratedOptionsAreReviewedBeforeApplication() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let original = store.activeSchedule?.id
        try await store.generate()
        XCTAssertEqual(store.options.count, 2)
        XCTAssertEqual(store.activeSchedule?.id, original)
        let first = try XCTUnwrap(store.options.first)
        XCTAssertFalse(store.details(first).items.isEmpty)
        try await store.apply(first)
        XCTAssertNotEqual(store.activeSchedule?.id, original)
        XCTAssertFalse(store.optionsAreStale)
        try await store.loadSelection()
        XCTAssertFalse(store.optionsAreStale)
    }
    @MainActor func testGroupSelectionDoesNotLeakPreviousGroupItems() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        try await store.createGroup(name: "New crew", festivalID: DemoFixture.festivalID)
        XCTAssertEqual(store.group?.name, "New crew")
        XCTAssertNil(store.activeSchedule)
        XCTAssertTrue(store.groupItems.isEmpty)
        XCTAssertTrue(store.sentInvitations.isEmpty)
    }
    @MainActor func testMeetupReplyAndInvitation() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let meetup = try XCTUnwrap(store.meetups.first)
        try await store.respond(meetup, response: "no")
        XCTAssertEqual(store.meetupReplies[meetup.id], "no")
        XCTAssertEqual(store.meetups.first?.memberResponses?[DemoFixture.userID], "no")
        try await store.respond(meetup, response: "maybe")
        try await store.refreshMeetupState()
        XCTAssertEqual(store.meetupReplies[meetup.id], "maybe")
        XCTAssertEqual(store.meetups.first?.memberResponses, [
            DemoFixture.userID: "maybe", DemoFixture.id(2): "yes",
            DemoFixture.id(3): "maybe", DemoFixture.id(4): "no"
        ])
        try await store.removeMember(DemoFixture.id(4))
        try await store.invite(emails: ["daniel@example.com"])
        XCTAssertEqual(store.sentInvitations.first?.status, "pending")
        XCTAssertFalse(store.members.contains { $0.userId == DemoFixture.id(4) })
    }
}

extension SetSyncTests {
    @MainActor func testDemoScenariosExposePrototypeProblems() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        try await store.resetDemo(.overlap)
        XCTAssertTrue(AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: 15).contains { $0.overlap })
        try await store.resetDemo(.walking)
        XCTAssertTrue(AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: 15).contains { !$0.overlap && $0.availableMinutes == 5 })
        try await store.resetDemo(.noPlan)
        XCTAssertNil(store.activeSchedule); XCTAssertTrue(store.personalItems.isEmpty)
        try await store.resetDemo(.noGroup)
        XCTAssertTrue(store.groups.isEmpty); XCTAssertNil(store.group)
    }
    func testAgent4PreviewRowsWithoutDatabaseIDsDecode() throws {
        let json = #"{"summary":"Balanced trade-off","items":[{"performance_id":"p1","user_id":null,"item_type":"performance","start_time":"2026-11-14T17:00:00-05:00","end_time":"2026-11-14T17:45:00-05:00","label":"Nova (Main Stage)","stage_id":"s1"}]}"#
        let option = try APIClient.decoder().decode(OptionDetails.self, from: Data(json.utf8))
        XCTAssertEqual(option.items.count, 1)
        XCTAssertEqual(option.items[0].performanceId, "p1")
        XCTAssertEqual(option.explanation, "Balanced trade-off")
    }
    @MainActor func testSavingSharedAttendanceCreatesUserOwnedRows() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let shared = store.personalItems
        XCTAssertTrue(shared.contains { $0.userId == nil })
        try await store.savePersonal(shared)
        XCTAssertTrue(store.personalItems.allSatisfy { $0.userId == store.user?.id && $0.scheduleId == store.activeSchedule?.id })
        XCTAssertTrue(Set(store.personalItems.map(\.id)).isDisjoint(with: Set(shared.map(\.id))))
    }
    @MainActor func testTimingOrdersOffsetsByInstant() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let a = ScheduleItem(id: "a", scheduleId: "s", performanceId: nil, userId: nil, itemType: "break", startTime: "2026-11-14T17:00:00-05:00", endTime: "2026-11-14T17:45:00-05:00")
        let b = ScheduleItem(id: "b", scheduleId: "s", performanceId: nil, userId: nil, itemType: "break", startTime: "2026-11-14T22:15:00Z", endTime: "2026-11-14T22:30:00Z")
        XCTAssertEqual(AppStore.issues(items: [b,a], performances: [], walkMinutes: 15).count, 1)
    }
}

extension SetSyncTests {
    @MainActor func testNestedOverlapsAreAllFound() {
        func item(_ id: String, _ start: String, _ end: String) -> ScheduleItem {
            ScheduleItem(id: id, scheduleId: "s", performanceId: nil, userId: nil, itemType: "break", startTime: DemoFixture.timestamp(start), endTime: DemoFixture.timestamp(end))
        }
        let issues = AppStore.issues(items: [item("long", "17:00", "19:00"), item("short", "17:15", "17:45"), item("later", "18:00", "18:30")], performances: [], walkMinutes: 15)
        XCTAssertEqual(issues.count, 2)
        XCTAssertTrue(issues.allSatisfy(\.overlap))
    }
    @MainActor func testTimesAreShownInTheSelectedFestivalsTimezone() throws {
        defer { FestivalClock.zone = TimeZone(identifier: "UTC")! }
        let json = #"[{"id":"mi","name":"Michigan","timezone":"America/Detroit"},{"id":"ca","name":"California","timezone":"America/Los_Angeles"},{"id":"old","name":"Saved before timezones"}]"#
        let festivals = try APIClient.decoder().decode([Festival].self, from: Data(json.utf8))
        XCTAssertNil(festivals[2].timezone)
        let store = AppStore(repository: MockRepository())
        store.festivals = festivals
        // A break typed as "6-8 pm" at a Michigan festival is stored as 18:00-05:00 and must read 6 pm, not 1 pm.
        store.browsingFestivalID = "mi"
        XCTAssertEqual(FestivalClock.zone.identifier, "America/Detroit")
        XCTAssertEqual(FestivalClock.time("2026-11-12T18:00:00-05:00"), shown(hour: 18, in: "America/Detroit"))
        store.browsingFestivalID = "ca"
        XCTAssertEqual(FestivalClock.zone.identifier, "America/Los_Angeles")
        XCTAssertEqual(FestivalClock.time("2026-11-12T18:00:00-08:00"), shown(hour: 18, in: "America/Los_Angeles"))
        store.browsingFestivalID = "old"
        XCTAssertEqual(FestivalClock.zone.secondsFromGMT(), 0)
    }
    @MainActor func testLateSetsAndDefaultMeetupUseFestivalLocalDay() throws {
        defer { FestivalClock.zone = TimeZone(identifier: "UTC")! }
        let json = #"[{"id":"mi","name":"Michigan","timezone":"America/Detroit"},{"id":"ca","name":"California","timezone":"America/Los_Angeles"}]"#
        let store = AppStore(repository: MockRepository())
        store.festivals = try APIClient.decoder().decode([Festival].self, from: Data(json.utf8))
        store.browsingFestivalID = "mi"
        // 8 pm on Nov 12 in Detroit is stored as 01:00 UTC on Nov 13; it still belongs to Nov 12.
        let lateSet = "2026-11-13T01:00:00+00:00"
        XCTAssertEqual(FestivalClock.dayKey(lateSet), "2026-11-12")
        store.performances = [Performance(id: "p", festivalId: "mi", artistId: "a", stageId: "s", startTime: lateSet, endTime: "2026-11-13T02:00:00+00:00")]
        XCTAssertEqual(store.days, ["2026-11-12"])
        // The default meetup is 8 pm at the festival, not a fixed -05:00.
        XCTAssertEqual(FestivalClock.at(hour: 20, onDayOf: lateSet), FestivalClock.date("2026-11-12T20:00:00-05:00"))
        store.browsingFestivalID = "ca"
        XCTAssertEqual(FestivalClock.at(hour: 20, onDayOf: "2026-11-12T18:00:00-08:00"), FestivalClock.date("2026-11-12T20:00:00-08:00"))
    }
    /// How the device's locale writes `hour`:00 on 2026-11-12 at a festival in `zone` (e.g. "6:00 PM" or "18:00").
    private func shown(hour: Int, in zone: String) -> String {
        var calendar = Calendar(identifier: .gregorian); calendar.timeZone = TimeZone(identifier: zone)!
        let date = calendar.date(from: DateComponents(year: 2026, month: 11, day: 12, hour: hour))!
        let formatter = DateFormatter(); formatter.timeZone = calendar.timeZone; formatter.dateStyle = .none; formatter.timeStyle = .short
        return formatter.string(from: date)
    }
}

extension SetSyncTests {
    @MainActor func testReviewAndSaveScheduleEditsInDemo() async throws {
        let repository = MockRepository()
        let store = AppStore(repository: repository)
        await store.start()
        let original = store.personalItems
        let shared = store.groupItems
        let nova = try XCTUnwrap(original.first { $0.performanceId == DemoFixture.id(40) })
        let originalBreak = try XCTUnwrap(original.first { $0.itemType == "break" })
        let echo = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(41) })
        let harbor = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(46) })
        let overnight = ScheduleItem(id: UUID().uuidString, scheduleId: nova.scheduleId, performanceId: nil,
                                     userId: store.user?.id, itemType: "break",
                                     startTime: DemoFixture.timestamp("23:55"), endTime: DemoFixture.timestamp("00:20", day: "15"))
        let editedBreak = originalBreak.replacing(with: ScheduleItem(
            id: overnight.id, scheduleId: nova.scheduleId, performanceId: nil, userId: store.user?.id,
            itemType: "break", startTime: originalBreak.startTime, endTime: DemoFixture.timestamp("18:40")
        ))
        let draft = [overnight, editedBreak, nova.replacing(with: store.item(for: echo))]
        let review = PersonalPlanReview(original: original, proposed: draft, performances: store.performances, walkingMinutes: 15)
        XCTAssertTrue(review.canSave)
        XCTAssertEqual(review.removed.count, 3)
        XCTAssertEqual(review.added.map(\.itemType), ["performance", "break", "break"])

        // Preview and cancellation leave the repository untouched.
        try await store.loadSelection()
        XCTAssertEqual(store.personalItems, original)
        let historyBeforeSave = try await store.personalHistory()
        XCTAssertTrue(historyBeforeSave.isEmpty)

        try await store.savePersonal(draft)
        try await store.loadSelection()
        XCTAssertEqual(store.personalItems.map(\.itemType), ["performance", "break", "break"])
        XCTAssertEqual(store.personalItems.last?.endTime, overnight.endTime)
        XCTAssertEqual(store.groupItems, shared)

        let firstHistory = try await store.personalHistory()
        let revision = try XCTUnwrap(firstHistory.first)
        XCTAssertNotNil(FestivalClock.date(revision.savedAt))
        XCTAssertEqual(revision.changes.compactMap { $0.after?.label }, ["Echo", "Break", "Break"])
        XCTAssertEqual(revision.changes.first?.before?.label, "Nova")
        XCTAssertEqual(revision.changes.first?.after?.stage, "Grove Stage")

        let savedEcho = try XCTUnwrap(store.personalItems.first)
        let sameSlotBreak = ScheduleItem(id: savedEcho.id, scheduleId: savedEcho.scheduleId, performanceId: nil,
                                         userId: savedEcho.userId, itemType: "break", startTime: savedEcho.startTime,
                                         endTime: savedEcho.endTime)
        let crossType = [sameSlotBreak, store.item(for: harbor)]
        try await store.savePersonal(crossType)
        let savedBreak = try XCTUnwrap(store.personalItems.first)
        try await store.savePersonal([savedBreak.replacing(with: store.item(for: echo))])
        let finalHistory = try await store.personalHistory()
        XCTAssertEqual(finalHistory.count, 3)
        XCTAssertEqual(finalHistory[1].changes.first?.after?.label, "Break")
        XCTAssertEqual(finalHistory[0].changes.first?.after?.label, "Echo")
        try await store.savePersonal([])
        try await store.loadSelection()
        XCTAssertTrue(store.personalItems.isEmpty)
    }

    @MainActor func testBreakValidationAndMidnightConflictsBlockConfirmation() throws {
        let store = AppStore(repository: MockRepository())
        store.festivals = [Festival(id: "mi", name: "Michigan", location: nil, startDate: nil, endDate: nil, timezone: "America/Detroit")]
        store.browsingFestivalID = "mi"
        let start = try XCTUnwrap(FestivalClock.date(DemoFixture.timestamp("23:55")))
        XCTAssertNil(PlanBreakTime(start: start, minutes: 0).end)
        XCTAssertNil(PlanBreakTime(start: start, minutes: -1).end)
        XCTAssertNil(PlanBreakTime(start: start, minutes: 1441).end)
        let end = try XCTUnwrap(PlanBreakTime(start: start, minutes: 20).end)
        XCTAssertEqual(FestivalClock.dayKey(FestivalClock.iso(end)), "2026-11-15")
        XCTAssertEqual(FestivalClock.localDay("2026-11-15"), FestivalClock.date(DemoFixture.timestamp("00:00", day: "15")))
        let rest = ScheduleItem(id: "break", scheduleId: "s", performanceId: nil, userId: nil, itemType: "break",
                                startTime: FestivalClock.iso(start), endTime: FestivalClock.iso(end))
        let set = ScheduleItem(id: "set", scheduleId: "s", performanceId: "p", userId: nil, itemType: "performance",
                               startTime: DemoFixture.timestamp("23:50"), endTime: DemoFixture.timestamp("00:05", day: "15"))
        let review = PersonalPlanReview(original: [set], proposed: [rest, set], performances: [], walkingMinutes: 15)
        XCTAssertFalse(review.canSave)
        XCTAssertFalse(review.canSave(allowWalkingConflicts: true))
        XCTAssertEqual(review.issues.first?.first.id, set.id)
        XCTAssertTrue(review.issues.first?.overlap == true)
        XCTAssertFalse(PersonalPlanReview(original: [set], proposed: [set], performances: [], walkingMinutes: 0).canSave)
    }
}

extension SetSyncTests {
    @MainActor func testReplacementOverlapAndIndependentAdditions() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let nova = try XCTUnwrap(store.personalItems.first { $0.performanceId == DemoFixture.id(40) })
        let later = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(44) })
        XCTAssertFalse(nova.canReplace(withType: "performance", start: later.startTime, end: later.endTime))
        XCTAssertFalse(nova.canReplace(withType: "break", start: nova.endTime, end: later.endTime))
        XCTAssertTrue(nova.canReplace(withType: "break", start: nova.startTime, end: nova.endTime))
        do {
            try await store.savePersonal([nova.replacing(with: store.item(for: later))])
            XCTFail("A set in a later slot must be added as a separate item")
        } catch let error as APIError {
            XCTAssertTrue(error.message.contains("overlap"))
        }
        try await store.savePersonal([store.item(for: later)])
        XCTAssertEqual(store.personalItems.first?.performanceId, later.id)
    }

    @MainActor func testShortBreakDoesNotSuppressWalkingWarning() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let lumen = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(42) })
        let vale = try XCTUnwrap(store.performances.first { $0.id == DemoFixture.id(43) })
        let first = store.item(for: lumen)
        let last = store.item(for: vale)
        let rest = ScheduleItem(id: "break", scheduleId: first.scheduleId, performanceId: nil, userId: nil,
                                itemType: "break", startTime: first.endTime, endTime: last.startTime)
        let issues = AppStore.issues(items: [first, rest, last], performances: store.performances, walkMinutes: 15)
        XCTAssertEqual(issues.count, 1)
        XCTAssertEqual(issues.first?.overlap, false)
        XCTAssertEqual(issues.first?.availableMinutes, 0)
    }
}

extension SetSyncTests {
    @MainActor func testWalkingResolverSuggestsSameStageSwapAndAllowsOneFixAtATime() throws {
        func set(_ id: String, _ stage: String, _ start: String, _ end: String) -> Performance {
            Performance(id: id, festivalId: "festival", artistId: id, stageId: stage,
                        startTime: DemoFixture.timestamp(start), endTime: DemoFixture.timestamp(end))
        }
        let first = set("first", "a", "09:00", "10:00")
        let second = set("second", "b", "10:00", "11:00")
        let third = set("third", "a", "13:00", "14:00")
        let fourth = set("fourth", "b", "14:00", "15:00")
        let sameStage = set("swap", "b", "09:00", "10:00")
        let overlapping = set("overlap", "b", "09:30", "10:30")
        let original = [first, second, third, fourth].map {
            ScheduleItem(id: $0.id, scheduleId: "plan", performanceId: $0.id, userId: nil,
                         itemType: "performance", startTime: $0.startTime, endTime: $0.endTime)
        }
        let performances = [first, second, third, fourth, sameStage, overlapping]
        let issues = AppStore.issues(items: original, performances: performances, walkMinutes: 15)
        XCTAssertEqual(issues.count, 2)
        let issue = try XCTUnwrap(issues.first)
        let options = WalkingReplacement.options(for: issue, items: original, performances: performances, walkingMinutes: 15)
        XCTAssertEqual(options.map(\.performance.id), ["swap"])
        let proposed = try XCTUnwrap(options.first?.proposed)
        let review = PersonalPlanReview(original: original, proposed: proposed, performances: performances, walkingMinutes: 15)
        XCTAssertTrue(review.canSave)
        XCTAssertEqual(review.issues.map(\.first.id), ["third"])

        let reverse = PersonalPlanReview(original: proposed, proposed: original, performances: performances, walkingMinutes: 15)
        XCTAssertFalse(reverse.canSave)
        XCTAssertTrue(reverse.canSave(allowWalkingConflicts: true))
        XCTAssertEqual(reverse.blockingIssues.map(\.first.id), ["first"])
    }
}

extension SetSyncTests {
    @MainActor func testBreakAdjustsAndPersistsPartialAttendance() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let original = store.personalItems
        let group = store.groupItems
        let set = try XCTUnwrap(original.first { $0.performanceId == DemoFixture.id(40) })
        let published = try XCTUnwrap(store.performance(set))
        func rest(_ start: String, _ end: String) -> ScheduleItem {
            ScheduleItem(id: UUID().uuidString, scheduleId: set.scheduleId, performanceId: nil,
                         userId: store.user?.id, itemType: "break", startTime: DemoFixture.timestamp(start),
                         endTime: DemoFixture.timestamp(end))
        }
        let breakInMiddle = rest("17:15", "17:30")
        let adjusted = accommodateBreaks(in: original + [breakInMiddle], comparedTo: original)
        let segments = adjusted.filter { $0.performanceId == published.id }
        XCTAssertEqual(segments.map(\.startTime), [published.startTime, breakInMiddle.endTime])
        XCTAssertEqual(segments.map(\.endTime), [breakInMiddle.startTime, published.endTime])
        XCTAssertEqual(segments.compactMap { $0.attendanceNote(for: published) }, ["Leave early", "Arrive late"])
        XCTAssertEqual(Set(segments.map(\.id)).count, 2)

        let skip = accommodateBreaks(in: [set, rest("17:00", "17:45")], comparedTo: [set])
        XCTAssertEqual(skip.map(\.itemType), ["break"])
        let late = accommodateBreaks(in: [set, rest("16:50", "17:10")], comparedTo: [set])
        XCTAssertEqual(late.last?.attendanceNote(for: published), "Arrive late")
        let early = accommodateBreaks(in: [set, rest("17:30", "17:50")], comparedTo: [set])
        XCTAssertEqual(early.first?.attendanceNote(for: published), "Leave early")

        let review = PersonalPlanReview(original: original, proposed: adjusted, performances: store.performances, walkingMinutes: 15)
        XCTAssertTrue(review.canSave)
        try await store.savePersonal(adjusted)
        try await store.loadSelection()
        XCTAssertEqual(store.personalItems.filter { $0.performanceId == published.id }.map(\.endTime), segments.map(\.endTime))
        XCTAssertEqual(store.performance(set)?.endTime, published.endTime)
        XCTAssertEqual(store.groupItems, group)
        let history = try await store.personalHistory()
        XCTAssertEqual(history.first?.changes.first?.after?.endTime, breakInMiddle.startTime)
    }
}

extension SetSyncTests {
    @MainActor func testBreakNameAndLocationSurviveEditsInDemo() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let original = store.personalItems
        let rest = try XCTUnwrap(original.first { $0.itemType == "break" })
        let named = ScheduleItem(id: rest.id, scheduleId: rest.scheduleId, performanceId: nil,
                                 userId: rest.userId, itemType: "break", startTime: rest.startTime,
                                 endTime: rest.endTime, breakName: "Bathroom break", breakLocation: "East bathrooms")
        let draft = original.map { $0.id == rest.id ? $0.replacing(with: named) : $0 }
        XCTAssertTrue(PersonalPlanReview(original: original, proposed: draft,
                                         performances: store.performances, walkingMinutes: 15).canSave)
        try await store.savePersonal(draft)
        try await store.loadSelection()
        let saved = try XCTUnwrap(store.personalItems.first { $0.itemType == "break" })
        XCTAssertEqual(store.title(saved), "Bathroom break")
        XCTAssertEqual(store.subtitle(saved), "East bathrooms")
        let history = try await store.personalHistory()
        XCTAssertEqual(history.first?.changes.first?.before?.label, "Break")
        XCTAssertEqual(history.first?.changes.first?.after?.label, "Bathroom break")
        XCTAssertEqual(history.first?.changes.first?.after?.location, "East bathrooms")
        XCTAssertNil(history.first?.changes.first?.after?.stage)
    }
}
