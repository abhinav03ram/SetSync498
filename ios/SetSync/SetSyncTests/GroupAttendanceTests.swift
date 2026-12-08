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

    @MainActor func testDemoGroupViewReflectsEveryMembersPersonalPlan() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        try await store.resetDemo(.split)
        store.scope = .group
        let alex = DemoFixture.id(1), sam = DemoFixture.id(2), jordan = DemoFixture.id(3), daniel = DemoFixture.id(4)
        let agenda = store.groupAgenda
        func entry(_ performance: Int) -> ScheduleItem? { agenda.first { $0.performanceId == DemoFixture.id(performance) } }

        // Harbor is still on the shared agenda, but nobody is going.
        XCTAssertTrue(store.groupItems.contains { $0.performanceId == DemoFixture.id(46) })
        XCTAssertNil(entry(46))
        // Mira Sol: only the two people still going.
        XCTAssertEqual(entry(47).map(store.attendees), [alex, sam])
        XCTAssertEqual(entry(47)?.isInherited, true)
        // The shared break: everyone.
        let rest = try XCTUnwrap(agenda.first { $0.itemType == "break" && $0.breakName == nil })
        XCTAssertEqual(store.attendees(rest), [alex, sam, jordan, daniel])

        // Around 19:00 all four are somewhere different: one split with a lane each.
        let splits = ScheduleAgendaDay.build(items: store.visibleItems, meetups: [], groupID: store.selectedGroupID, splits: true)
            .flatMap(\.items).compactMap { entry -> [ScheduleItem]? in
                if case .split(let items) = entry { return items } else { return nil }
            }
        let fourWay = try XCTUnwrap(splits.first { $0.count == 4 })
        XCTAssertEqual(Set(fourWay.flatMap(store.attendees)), [alex, sam, jordan, daniel])
        XCTAssertTrue(fourWay.allSatisfy { store.attendees($0).count == 1 })
        XCTAssertEqual(fourWay.first { $0.breakName == "Tacos" }?.isInherited, false)
    }

    @MainActor func testSavingAPersonalPlanUpdatesTheGroupView() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let nova = try XCTUnwrap(store.groupAgenda.first { $0.performanceId == DemoFixture.id(40) })
        XCTAssertTrue(store.attendees(nova).contains(DemoFixture.userID))

        try await store.savePersonal(store.personalItems.filter { $0.performanceId != DemoFixture.id(40) })
        XCTAssertEqual(store.notice, "Saved to your plan.")
        let after = try XCTUnwrap(store.groupAgenda.first { $0.performanceId == DemoFixture.id(40) })
        XCTAssertFalse(store.attendees(after).contains(DemoFixture.userID))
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
