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
        await store.start(); try store.saveOffline()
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
        try await store.removeMember(DemoFixture.id(4))
        try await store.invite([DemoFixture.id(4)])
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
