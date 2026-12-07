import XCTest
@testable import SetSync

final class LineupFiltersTests: XCTestCase {
    func testIncludesAnyPositiveOverlapAndExcludesTouchingEndpoints() throws {
        var filters = LineupFilters()
        filters.timeRange = try XCTUnwrap(LineupFilters.timeRange(
            from: instant("18:00"), to: instant("19:00")
        ))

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
        filters.timeRange = try XCTUnwrap(LineupFilters.timeRange(
            from: instant("03:45"), to: instant("04:15")
        ))
        XCTAssertTrue(filters.includes(overnight, priority: .mustSee))
        XCTAssertFalse(filters.includes(overnight, priority: .interested))
        XCTAssertFalse(filters.includes(performance("03:30", "04:30", stageID: "canopy"), priority: .mustSee))
        XCTAssertFalse(filters.includes(performance("03:00", "03:45"), priority: .mustSee))
        filters.day = "2026-06-06"
        XCTAssertFalse(filters.includes(overnight, priority: .mustSee))
        filters.day = ""
        filters.timeRange = try XCTUnwrap(LineupFilters.timeRange(
            from: instant("04:00"), to: instant("04:15")
        ))
        XCTAssertTrue(filters.includes(overnight, priority: .mustSee))
    }

    func testInvalidRangesAndReset() throws {
        let start = try instant("18:00")
        let end = try instant("19:00")
        XCTAssertNil(LineupFilters.timeRange(from: start, to: start))
        XCTAssertNil(LineupFilters.timeRange(from: end, to: start))

        var filters = LineupFilters(search: "Nova", day: "2026-06-07", stageID: "canopy",
                                    mustOnly: true, timeRange: start..<end)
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
        let end = try XCTUnwrap(FestivalClock.date(set.endTime))
        filters.day = FestivalClock.dayKey(set.startTime)
        filters.stageID = set.stageId
        filters.timeRange = (end - 60)..<end
        XCTAssertEqual(results.filter { filters.includes($0, priority: nil) }.map(\.id), [set.id])
        filters.timeRange = end..<(end + 60)
        XCTAssertTrue(results.filter { filters.includes($0, priority: nil) }.isEmpty)
    }

    private func instant(_ time: String) throws -> Date {
        try XCTUnwrap(FestivalClock.date("2026-06-06T\(time):00Z"))
    }

    private func performance(_ start: String, _ end: String, stageID: String = "grove") -> Performance {
        Performance(id: start, festivalId: "festival", artistId: "artist", stageId: stageID,
                    startTime: "2026-06-06T\(start):00Z", endTime: "2026-06-06T\(end):00Z")
    }
}
