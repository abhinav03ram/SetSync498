import XCTest
@testable import SetSync

final class GroupAttendanceTests: XCTestCase {
    private func item(_ id: String, _ start: String, _ end: String, kind: String = "performance") -> ScheduleItem {
        ScheduleItem(id: id, scheduleId: "plan", performanceId: kind == "performance" ? "set-" + id : nil, userId: nil,
                     itemType: kind, startTime: "2026-06-07T\(start):00Z", endTime: "2026-06-07T\(end):00Z")
    }

    func testGroupViewChainsOverlapsIntoOneSplitAndLeavesSeparateEntriesAlone() {
        let lunch = item("lunch", "12:00", "12:30", kind: "break")
        // a overlaps b, b overlaps c, a and c never overlap: still one split.
        let a = item("a", "13:00", "14:00"), b = item("b", "13:45", "15:00"), c = item("c", "14:30", "15:15")
        let later = item("later", "16:00", "17:00")
        let reunion = Meetup(id: "reunion", groupId: "group", location: "Gate", meetupTime: "2026-06-07T14:00:00Z",
                             createdBy: "alex", status: "planned")

        let grouped = ScheduleAgendaDay.build(items: [later, c, a, lunch, b], meetups: [reunion], groupID: "group", splits: true)
            .flatMap(\.items)
        XCTAssertEqual(grouped.map(\.id), ["schedule-lunch", "split-a+b+c", "meetup-reunion", "schedule-later"])

        let personal = ScheduleAgendaDay.build(items: [a, b], meetups: [], groupID: "group").flatMap(\.items)
        XCTAssertEqual(personal.map(\.id), ["schedule-a", "schedule-b"], "Only the group view collapses overlaps")
    }

    @MainActor func testGroupViewIsTheSharedAgendaWhateverMembersPlan() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        try await store.resetDemo(.split)
        store.scope = .group
        // In this demo every member changed their own plan: nobody still goes to Harbor, and one added a Tacos break.
        XCTAssertEqual(store.groupAgenda, store.groupItems)
        XCTAssertTrue(store.groupAgenda.contains { $0.performanceId == DemoFixture.id(46) })
        XCTAssertFalse(store.groupAgenda.contains { $0.breakName == "Tacos" })
    }

    @MainActor func testSavingAPersonalPlanLeavesTheGroupViewAlone() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let before = store.groupAgenda
        XCTAssertTrue(before.contains { $0.performanceId == DemoFixture.id(40) })

        try await store.savePersonal(store.personalItems.filter { $0.performanceId != DemoFixture.id(40) })
        XCTAssertEqual(store.notice, "Saved to your plan.")
        XCTAssertFalse(store.personalItems.contains { $0.performanceId == DemoFixture.id(40) })
        XCTAssertEqual(store.groupAgenda, before)
    }

    @MainActor func testInitials() async {
        let store = AppStore(repository: MockRepository())
        await store.start()
        store.userNames["two-words"] = "Jordan Lee"
        store.userNames["three-words"] = "Mary Ann Smith"
        XCTAssertEqual(store.initials(DemoFixture.id(2)), "S")
        XCTAssertEqual(store.initials("two-words"), "JL")
        XCTAssertEqual(store.initials("three-words"), "MS")
    }
}
