import XCTest
@testable import SetSync

final class ScheduleAgendaTests: XCTestCase {
    private func item(_ id: String, kind: String = "performance", time: String,
                      performance: String? = nil, user: String? = nil) -> ScheduleItem {
        ScheduleItem(id: id, scheduleId: "plan", performanceId: performance, userId: user,
                     itemType: kind, startTime: time, endTime: time)
    }

    private func meetup(_ id: String, time: String, group: String = "group", status: String = "planned") -> Meetup {
        Meetup(id: id, groupId: group, location: "Main Stage", meetupTime: time, createdBy: "organizer", status: status)
    }

    @MainActor func testChronologicalAgendaUsesFestivalDaysAndPreservesSimultaneousSplitEntries() throws {
        let oldZone = FestivalClock.zone
        FestivalClock.zone = try XCTUnwrap(TimeZone(identifier: "America/Detroit"))
        defer { FestivalClock.zone = oldZone }

        let splitA = item("a", time: "2026-06-08T01:00:00Z", performance: "set-a", user: "alex")
        let splitB = item("b", time: "2026-06-07T21:00:00-04:00", performance: "set-b", user: "bell")
        let rest = item("dinner", kind: "break", time: "2026-06-08T00:30:00Z")
        let reunion = meetup("reunion", time: "2026-06-08T00:45:00Z")
        let nextDay = meetup("next-day", time: "2026-06-08T04:00:00Z")

        let days = ScheduleAgendaDay.build(items: [splitB, splitA, rest], meetups: [nextDay, reunion], groupID: "group")
        XCTAssertEqual(days.map(\.id), ["2026-06-07", "2026-06-08"])
        XCTAssertEqual(days.first?.items.map(\.id), ["schedule-dinner", "meetup-reunion", "schedule-a", "schedule-b"])
        XCTAssertEqual(days.last?.items.map(\.id), ["meetup-next-day"])
    }

    func testAgendaUsesOnlyPersistedPlannedMeetupsFromTheCurrentGroup() {
        let time = "2026-06-08T01:00:00Z"
        let suggestion = item("generated-reunion", kind: "meetup", time: time)
        let reunion = meetup("reunion", time: time)
        let cancelled = meetup("cancelled", time: time, status: "cancelled")
        let otherGroup = meetup("private", time: time, group: "other")
        let entries = ScheduleAgendaDay.build(items: [suggestion], meetups: [reunion, cancelled, reunion, otherGroup],
                                              groupID: "group").flatMap(\.items)
        XCTAssertEqual(entries.map(\.id), ["meetup-reunion"])
    }

    func testGroupEditMatchesEveryExistingSplitAssignmentForTheSamePerformance() {
        let first = item("a", time: "2026-06-08T01:00:00Z", performance: "same", user: "alex")
        let second = item("b", time: "2026-06-08T01:30:00Z", performance: "same", user: "bell")
        let differentSet = item("c", time: "2026-06-08T01:00:00Z", performance: "different", user: "alex")
        let general = item("d", time: "2026-06-08T01:00:00Z", performance: "same")

        XCTAssertTrue(first.sharesGroupEdit(with: second))
        XCTAssertFalse(first.sharesGroupEdit(with: differentSet))
        XCTAssertFalse(first.sharesGroupEdit(with: general))
    }
}

extension ScheduleAgendaTests {
    @MainActor func testDemoGroupSaveRequiresCurrentRevisionAndLeavesEmptySnapshotIntact() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        XCTAssertTrue(store.canEditGroupSchedule)
        let organizer = try XCTUnwrap(store.user)
        store.user = User(id: DemoFixture.id(2), name: "Sam", email: "sam@example.com", createdAt: organizer.createdAt)
        XCTAssertFalse(store.canEditGroupSchedule)
        store.user = organizer

        let schedule = try XCTUnwrap(store.activeSchedule)
        let original = store.groupItems
        let set = try XCTUnwrap(original.first { $0.itemType == "performance" })
        let edited = set.attending(from: set.startTime, until: DemoFixture.timestamp("17:15"))
        let revised = original.map { $0.id == set.id ? edited : $0 }
        try await store.savePersonal([])
        try await store.saveGroup(revised, scheduleID: schedule.id, expectedRevision: schedule.revision ?? 0,
                                  allowWalkingConflicts: false)
        XCTAssertTrue(store.personalItems.isEmpty)
        XCTAssertEqual(store.groupItems.first { $0.id == set.id }?.endTime, edited.endTime)
        let history = try await store.groupHistory()
        XCTAssertEqual(history.count, 1)
        do {
            try await store.saveGroup(original, scheduleID: schedule.id, expectedRevision: schedule.revision ?? 0,
                                      allowWalkingConflicts: false)
            XCTFail("An old draft should not overwrite the current group plan")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "409")
        }

        let overlappingBreak = ScheduleItem(id: UUID().uuidString, scheduleId: schedule.id, performanceId: nil,
                                            userId: nil, itemType: "break", startTime: edited.startTime,
                                            endTime: edited.endTime)
        do {
            try await store.saveGroup(revised + [overlappingBreak], scheduleID: schedule.id,
                                      expectedRevision: store.activeSchedule?.revision ?? 0, allowWalkingConflicts: true)
            XCTFail("An overlapping break should not be saved")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "422")
        }
    }
}
