import XCTest
@testable import SetSync

final class LineupFiltersTests: XCTestCase {
    @MainActor func testIncludesAnyPositiveOverlapAndExcludesTouchingEndpoints() throws {
        let previousZone = FestivalClock.zone
        defer { FestivalClock.zone = previousZone }
        FestivalClock.zone = try XCTUnwrap(TimeZone(secondsFromGMT: 0))
        var filters = LineupFilters()
        filters.timeRange = try XCTUnwrap(LineupTimeRange(startMinute: 18 * 60, endMinute: 19 * 60))

        for (start, end) in [("17:30", "18:30"), ("18:30", "19:30"),
                             ("17:30", "19:30"), ("18:15", "18:45"), ("18:00", "19:00")] {
            XCTAssertTrue(filters.includes(performance(start, end), priority: nil))
        }
        for (start, end) in [("17:00", "18:00"), ("19:00", "20:00"), ("18:30", "18:30")] {
            XCTAssertFalse(filters.includes(performance(start, end), priority: nil))
        }
    }

    @MainActor func testMidnightRangeCombinesWithFestivalDayStageAndPriority() throws {
        let previousZone = FestivalClock.zone
        defer { FestivalClock.zone = previousZone }
        FestivalClock.zone = try XCTUnwrap(TimeZone(identifier: "America/Detroit"))

        // In Detroit, the set is June 5 at 11:30 PM through June 6 at 12:30 AM.
        let overnight = performance("03:30", "04:30")
        var filters = LineupFilters(day: "2026-06-05", stageID: "grove", mustOnly: true)
        filters.timeRange = try XCTUnwrap(LineupTimeRange(startMinute: 23 * 60 + 45, endMinute: 15))
        XCTAssertTrue(filters.includes(overnight, priority: .mustSee))
        XCTAssertFalse(filters.includes(overnight, priority: .interested))
        XCTAssertFalse(filters.includes(performance("03:30", "04:30", stageID: "canopy"), priority: .mustSee))
        XCTAssertFalse(filters.includes(performance("03:00", "03:45"), priority: .mustSee))
        filters.day = "2026-06-06"
        XCTAssertFalse(filters.includes(overnight, priority: .mustSee))
        filters.day = ""
        filters.timeRange = try XCTUnwrap(LineupTimeRange(startMinute: 0, endMinute: 15))
        XCTAssertTrue(filters.includes(overnight, priority: .mustSee))
    }

    func testOvernightClockRangeRepeatsAcrossDays() throws {
        let range = try XCTUnwrap(LineupTimeRange(startMinute: 23 * 60, endMinute: 2 * 60))
        XCTAssertTrue(range.endsNextDay)
        let zone = try XCTUnwrap(TimeZone(identifier: "America/Detroit"))
        for day in ["06", "07"] {
            let start = try XCTUnwrap(FestivalClock.date("2026-06-\(day)T05:00:00Z"))
            let end = try XCTUnwrap(FestivalClock.date("2026-06-\(day)T05:30:00Z"))
            XCTAssertTrue(range.overlaps(start: start, end: end, in: zone))
            XCTAssertFalse(range.overlaps(start: start + 3600, end: end + 3600, in: zone))
        }
    }

    func testInvalidRangesAndReset() throws {
        XCTAssertNil(LineupTimeRange(startMinute: 1080, endMinute: 1080))
        XCTAssertNil(LineupTimeRange(startMinute: 1080, endMinute: 1440))
        let range = try XCTUnwrap(LineupTimeRange(startMinute: 1080, endMinute: 1140))

        var filters = LineupFilters(search: "Nova", day: "2026-06-07", stageID: "canopy",
                                    mustOnly: true, timeRange: range)
        let set = performance("16:00", "17:00")
        XCTAssertFalse(filters.includes(set, priority: nil))
        filters.reset()
        XCTAssertTrue(filters.search.isEmpty)
        XCTAssertTrue(filters.day.isEmpty)
        XCTAssertTrue(filters.stageID.isEmpty)
        XCTAssertFalse(filters.mustOnly)
        XCTAssertNil(filters.timeRange)
        XCTAssertTrue(filters.includes(set, priority: nil))
    }

    @MainActor func testTimeFilterNarrowsDemoSearchResults() async throws {
        let repository = MockRepository()
        let store = AppStore(repository: repository)
        let previousZone = FestivalClock.zone
        defer { FestivalClock.zone = previousZone }
        await store.start()

        var filters = LineupFilters(search: "Nova")
        let results: [Performance] = try await repository.execute(APIRequest(
            "performances/search", query: ["q": filters.search, "festival_id": DemoFixture.festivalID]
        ))
        let set = try XCTUnwrap(results.first { $0.id == DemoFixture.id(40) })
        filters.day = FestivalClock.dayKey(set.startTime)
        filters.stageID = set.stageId
        filters.timeRange = LineupTimeRange(startMinute: 17 * 60 + 44, endMinute: 17 * 60 + 45)
        XCTAssertEqual(results.filter { filters.includes($0, priority: nil) }.map(\.id), [set.id])
        filters.timeRange = LineupTimeRange(startMinute: 17 * 60 + 45, endMinute: 17 * 60 + 46)
        XCTAssertTrue(results.filter { filters.includes($0, priority: nil) }.isEmpty)
    }

    private func performance(_ start: String, _ end: String, stageID: String = "grove") -> Performance {
        Performance(id: start, festivalId: "festival", artistId: "artist", stageId: stageID,
                    startTime: "2026-06-06T\(start):00Z", endTime: "2026-06-06T\(end):00Z")
    }
}
