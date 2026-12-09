import Foundation

struct GroupCalendarLayout {
    static let pointsPerHour: CGFloat = 120
    static let markerHeight: CGFloat = 24

    struct Event: Identifiable {
        let item: ScheduleItem
        let start: Date
        let end: Date
        let column: Int
        var columns: Int = 1
        var id: String { item.id }
        var height: CGFloat { GroupCalendarLayout.points(end.timeIntervalSince(start)) }
    }

    struct Marker: Identifiable {
        let meetup: Meetup
        let time: Date
        let column: Int
        var id: String { meetup.id }
    }

    let start: Date
    let end: Date
    let hours: [Date]
    let events: [Event]
    let markers: [Marker]
    let markerColumns: Int
    var maxEventColumns: Int { events.map(\.columns).max() ?? 1 }
    var height: CGFloat { offset(end) }

    static func points(_ seconds: TimeInterval) -> CGFloat { CGFloat(seconds / 3600) * pointsPerHour }
    func offset(_ time: Date) -> CGFloat { Self.points(time.timeIntervalSince(start)) }

    init?(entries: [ScheduleAgendaItem], zone: TimeZone) {
        var timed: [(item: ScheduleItem, start: Date, end: Date)] = []
        var points: [(meetup: Meetup, time: Date)] = []
        for entry in entries {
            switch entry {
            case .schedule(let item):
                if let start = FestivalClock.date(item.startTime), let end = FestivalClock.date(item.endTime), start < end {
                    timed.append((item, start, end))
                }
            case .meetup(let meetup):
                if let time = FestivalClock.date(meetup.meetupTime) { points.append((meetup, time)) }
            case .split(let items):
                for item in items {
                    if let start = FestivalClock.date(item.startTime), let end = FestivalClock.date(item.endTime), start < end {
                        timed.append((item, start, end))
                    }
                }
            }
        }

        let starts = timed.map(\.start) + points.map(\.time)
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        guard let first = starts.min(), let last = (timed.map(\.end) + points.map(\.time)).max(),
              let firstHour = calendar.dateInterval(of: .hour, for: first),
              let lastHour = calendar.dateInterval(of: .hour, for: last) else { return nil }
        start = firstHour.start
        end = last == lastHour.start && last > firstHour.start ? last : lastHour.end
        let rangeEnd = end
        hours = sequence(first: start) { hour in
            calendar.date(byAdding: .hour, value: 1, to: hour).flatMap { $0 <= rangeEnd ? $0 : nil }
        }.map { $0 }

        // The highest occupied column count applies to the whole connected cluster.
        // Half-open intervals free a column as soon as its previous event ends.
        var placed: [Event] = []
        var columnEnds: [Date] = []
        var clusterStart = 0
        var clusterEnd = Date.distantPast
        for entry in timed.sorted(by: { $0.start == $1.start ? $0.item.id < $1.item.id : $0.start < $1.start }) {
            if entry.start >= clusterEnd {
                for index in clusterStart..<placed.count { placed[index].columns = columnEnds.count }
                clusterStart = placed.count
                columnEnds.removeAll(keepingCapacity: true)
            }
            let column = Self.reserveColumn(at: entry.start, until: entry.end, ends: &columnEnds)
            placed.append(Event(item: entry.item, start: entry.start, end: entry.end, column: column))
            clusterEnd = max(clusterEnd, entry.end)
        }
        for index in clusterStart..<placed.count { placed[index].columns = columnEnds.count }
        events = placed

        // Marker labels occupy their own rail. Their tap targets reserve space there without
        // affecting event columns or giving meetups an attendance duration.
        var markerEnds: [Date] = []
        markers = points.sorted { $0.time == $1.time ? $0.meetup.id < $1.meetup.id : $0.time < $1.time }.map { point in
            let labelEnd = point.time.addingTimeInterval(Double(Self.markerHeight + 4) * 3600 / Double(Self.pointsPerHour))
            let column = Self.reserveColumn(at: point.time, until: labelEnd, ends: &markerEnds)
            return Marker(meetup: point.meetup, time: point.time, column: column)
        }
        markerColumns = markerEnds.count
    }

    private static func reserveColumn(at start: Date, until end: Date, ends: inout [Date]) -> Int {
        if let column = ends.firstIndex(where: { $0 <= start }) {
            ends[column] = end
            return column
        }
        ends.append(end)
        return ends.count - 1
    }

    static func attendees(for item: ScheduleItem) -> [String]? {
        guard let ids = item.attendeeIds else { return nil }
        var seen = Set<String>()
        return ids.filter { seen.insert($0).inserted }
    }
}
