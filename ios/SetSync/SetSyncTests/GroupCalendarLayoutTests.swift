import XCTest
@testable import SetSync

final class GroupCalendarLayoutTests: XCTestCase {
    private let utc = TimeZone(secondsFromGMT: 0)!

    private func event(_ id: String, _ start: String, _ end: String, kind: String = "performance") -> ScheduleAgendaItem {
        .schedule(ScheduleItem(id: id, scheduleId: "plan", performanceId: nil, userId: nil, itemType: kind,
                               startTime: "2026-06-07T\(start):00Z", endTime: "2026-06-07T\(end):00Z"))
    }

    func testSeparateAndBoundaryTouchingEventsUseFullWidthWithContinuousTime() throws {
        let day = try XCTUnwrap(GroupCalendarLayout(entries: [
            event("first", "09:00", "10:00"), event("second", "10:00", "10:30"),
            event("last", "12:10", "13:00")
        ], zone: utc))
        XCTAssertEqual(day.events.map(\.columns), [1, 1, 1])
        XCTAssertEqual(day.events.map { day.offset($0.start) }, [0, 120, 380])
        XCTAssertEqual(day.events[1].height, day.events[0].height / 2)
        XCTAssertEqual(day.hours.count, 5)
    }

    func testTwoThreeAndFourSimultaneousEventsHaveStableDistinctColumns() throws {
        for count in 2...4 {
            let entries = (0..<count).reversed().map { event("\($0)", "09:00", "10:00") }
            let day = try XCTUnwrap(GroupCalendarLayout(entries: entries, zone: utc))
            XCTAssertEqual(day.events.map(\.id), (0..<count).map(String.init))
            XCTAssertEqual(day.events.map(\.column), Array(0..<count))
            XCTAssertEqual(day.events.map(\.columns), Array(repeating: count, count: count))
            XCTAssertTrue(day.events.allSatisfy { $0.height == 120 && day.offset($0.start) == 0 })
        }
    }

    func testStaggeredClusterReusesColumnsAndPreservesTimeOffsets() throws {
        let day = try XCTUnwrap(GroupCalendarLayout(entries: [
            event("lunch", "10:00", "10:30", kind: "break"), event("vale", "10:10", "11:00"),
            event("third", "10:30", "10:50"), event("solo", "12:00", "13:00")
        ], zone: utc))
        XCTAssertEqual(day.events.map(\.column), [0, 1, 0, 0])
        XCTAssertEqual(day.events.map(\.columns), [2, 2, 2, 1])
        XCTAssertEqual(day.events.map { day.offset($0.start) }, [0, 20, 60, 240])
        XCTAssertEqual(day.events.map(\.height), [60, 100, 40, 120])
    }

    func testOvernightAndFractionalZoneRounding() throws {
        let zone = try XCTUnwrap(TimeZone(identifier: "Asia/Kolkata"))
        let day = try XCTUnwrap(GroupCalendarLayout(entries: [event("overnight", "18:10", "19:10")], zone: zone))
        XCTAssertEqual(FestivalClock.iso(day.start), "2026-06-07T17:30:00Z")
        XCTAssertEqual(FestivalClock.iso(day.end), "2026-06-07T19:30:00Z")
        XCTAssertEqual(day.events.first?.height, 120)
        XCTAssertEqual(day.hours.count, 3)
    }

    func testMeetupsRetainExactTimestampsAndUseTheirOwnColumns() throws {
        let meetups = ["a", "b"].map {
            ScheduleAgendaItem.meetup(Meetup(id: $0, groupId: "group", location: "Grove",
                                            meetupTime: "2026-06-07T09:10:00Z", createdBy: "alex", status: "planned"))
        }
        let day = try XCTUnwrap(GroupCalendarLayout(entries: meetups + [event("set", "09:00", "10:00")], zone: utc))
        XCTAssertEqual(day.events.map(\.columns), [1])
        XCTAssertEqual(day.markers.map(\.column), [0, 1])
        XCTAssertEqual(day.markers.map { day.offset($0.time) }, [20, 20])
        XCTAssertEqual(FestivalClock.iso(day.end), "2026-06-07T10:00:00Z")
        let pointsOnly = try XCTUnwrap(GroupCalendarLayout(entries: meetups, zone: utc))
        XCTAssertTrue(pointsOnly.events.isEmpty)
        XCTAssertEqual(pointsOnly.markerColumns, 2)
    }

    func testDistinctAttendanceIntervalsAndLabelsArePreserved() throws {
        guard case .schedule(var early) = event("early", "09:00", "09:20"),
              case .schedule(var late) = event("late", "09:15", "10:00") else { return XCTFail("Expected schedule entries") }
        early.attendeeIds = ["alex", "sam", "alex"]
        late.attendeeIds = ["jordan"]
        let day = try XCTUnwrap(GroupCalendarLayout(entries: [.schedule(early), .schedule(late)], zone: utc))
        XCTAssertEqual(day.events.map(\.item), [early, late])
        XCTAssertEqual(day.events.map(\.height), [40, 90])
        XCTAssertEqual(day.events.map { GroupCalendarLayout.attendees(for: $0.item) }, [["alex", "sam"], ["jordan"]])
        early.attendeeIds = nil
        XCTAssertNil(GroupCalendarLayout.attendees(for: early))
    }

    func testEmptyAgendaHasNoTimeline() {
        XCTAssertNil(GroupCalendarLayout(entries: [], zone: utc))
    }
}
