import Foundation

struct LineupFilters {
    var search = ""
    var day = ""
    var stageID = ""
    var mustOnly = false
    var timeRange: LineupTimeRange?

    mutating func reset() { self = Self() }

    func includes(_ performance: Performance, priority: Priority?) -> Bool {
        guard (day.isEmpty || FestivalClock.dayKey(performance.startTime) == day),
              (stageID.isEmpty || performance.stageId == stageID),
              (!mustOnly || priority == .mustSee) else { return false }

        guard let timeRange else { return true }
        guard let start = FestivalClock.date(performance.startTime),
              let end = FestivalClock.date(performance.endTime),
              start < end else { return false }
        return timeRange.overlaps(start: start, end: end, in: FestivalClock.zone)
    }
}

struct LineupTimeRange {
    let startMinute: Int
    let endMinute: Int
    var endsNextDay: Bool { endMinute < startMinute }

    init?(startMinute: Int, endMinute: Int) {
        guard (0..<1440).contains(startMinute), (0..<1440).contains(endMinute),
              startMinute != endMinute else { return nil }
        self.startMinute = startMinute
        self.endMinute = endMinute
    }

    func overlaps(start: Date, end: Date, in zone: TimeZone) -> Bool {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let startDay = calendar.startOfDay(for: start)
        // The early hours can overlap an overnight window that began yesterday.
        var day = endsNextDay ? calendar.date(byAdding: .day, value: -1, to: startDay) ?? startDay : startDay
        while day < end, let nextDay = calendar.date(byAdding: .day, value: 1, to: day) {
            let windowStart = calendar.date(bySettingHour: startMinute / 60, minute: startMinute % 60, second: 0, of: day)
            let windowEnd = calendar.date(bySettingHour: endMinute / 60, minute: endMinute % 60, second: 0, of: endsNextDay ? nextDay : day)
            if let windowStart, let windowEnd, windowStart < windowEnd,
               start < windowEnd, end > windowStart {
                return true
            }
            day = nextDay
        }
        return false
    }
}
