import Foundation

struct LineupFilters {
    var search = ""
    var day = ""
    var stageID = ""
    var mustOnly = false
    var timeRange: Range<Date>?

    mutating func reset() { self = Self() }

    func includes(_ performance: Performance, priority: Priority?) -> Bool {
        guard (day.isEmpty || FestivalClock.dayKey(performance.startTime) == day),
              (stageID.isEmpty || performance.stageId == stageID),
              (!mustOnly || priority == .mustSee) else { return false }

        guard let timeRange else { return true }
        guard let start = FestivalClock.date(performance.startTime),
              let end = FestivalClock.date(performance.endTime),
              start < end else { return false }
        // Touching either endpoint does not share any performance time.
        return start < timeRange.upperBound && end > timeRange.lowerBound
    }

    static func timeRange(from start: Date, to end: Date) -> Range<Date>? {
        start < end ? start..<end : nil
    }
}
