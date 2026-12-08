import XCTest
@testable import SetSync

final class AttendanceWindowTests: XCTestCase {
    private let overnight = Performance(
        id: "perf", festivalId: "festival", artistId: "artist", stageId: "stage",
        startTime: "2026-11-12T23:47:19-05:00", endTime: "2026-11-13T00:37:53-05:00"
    )

    func testAdjustBothEndpointsAcrossMidnightAndResetToExactOfficialTimes() throws {
        var window = try XCTUnwrap(AttendanceWindow(performance: overnight))
        let arrival = try XCTUnwrap(FestivalClock.date("2026-11-12T23:59:00-05:00"))
        let departure = try XCTUnwrap(FestivalClock.date("2026-11-13T00:08:00-05:00"))
        window.arrival = arrival
        window.departure = departure

        let planned = try XCTUnwrap(window.times)
        XCTAssertEqual(FestivalClock.date(planned.start), arrival)
        XCTAssertEqual(FestivalClock.date(planned.end), departure)
        XCTAssertEqual(departure.timeIntervalSince(arrival), 9 * 60)
        XCTAssertTrue(window.isPartial)

        window.reset()
        let full = try XCTUnwrap(window.times)
        XCTAssertEqual(full.start, overnight.startTime)
        XCTAssertEqual(full.end, overnight.endTime)
        XCTAssertFalse(window.isPartial)
    }

    func testInvalidWindowsCannotBeStaged() throws {
        var window = try XCTUnwrap(AttendanceWindow(performance: overnight))
        window.arrival = window.officialStart.addingTimeInterval(-1)
        XCTAssertNil(window.times)
        window.reset()
        window.departure = window.officialEnd.addingTimeInterval(1)
        XCTAssertNil(window.times)
        window.reset()
        window.departure = window.arrival
        XCTAssertNil(window.times)
        window.arrival = window.officialEnd
        XCTAssertNil(window.times)
    }

    func testExistingPartialWindowInitializesArrivalAndDeparture() throws {
        let item = ScheduleItem(id: "item", scheduleId: "schedule", performanceId: overnight.id,
                                userId: nil, itemType: "performance", startTime: "2026-11-12T23:55:00-05:00",
                                endTime: "2026-11-13T00:22:00-05:00")
        let restored = try XCTUnwrap(AttendanceWindow(performance: overnight, planned: item))
        XCTAssertEqual(restored.arrival, FestivalClock.date(item.startTime))
        XCTAssertEqual(restored.departure, FestivalClock.date(item.endTime))
        XCTAssertTrue(restored.isPartial)
    }

    @MainActor func testAttendanceWindowsDriveWalkingAndOverlapChecks() throws {
        let next = Performance(id: "next", festivalId: overnight.festivalId, artistId: "other", stageId: "other stage",
                               startTime: overnight.startTime, endTime: overnight.endTime)
        let first = ScheduleItem(id: "first", scheduleId: "schedule", performanceId: overnight.id,
                                 userId: nil, itemType: "performance", startTime: overnight.startTime,
                                 endTime: "2026-11-13T00:00:00-05:00")
        let second = ScheduleItem(id: "second", scheduleId: "schedule", performanceId: next.id,
                                  userId: nil, itemType: "performance", startTime: "2026-11-13T00:05:00-05:00",
                                  endTime: overnight.endTime)
        let performances = [overnight, next]
        XCTAssertTrue(AppStore.issues(items: [first, second], performances: performances, walkMinutes: 5).isEmpty)
        let walking = try XCTUnwrap(AppStore.issues(items: [first, second], performances: performances, walkMinutes: 10).first)
        XCTAssertFalse(walking.overlap)
        XCTAssertEqual(walking.availableMinutes, 5)
        let longer = first.attending(from: first.startTime, until: "2026-11-13T00:07:00-05:00")
        let overlap = try XCTUnwrap(AppStore.issues(items: [longer, second], performances: performances, walkMinutes: 10).first)
        XCTAssertTrue(overlap.overlap)
    }
}
