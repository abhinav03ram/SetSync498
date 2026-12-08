import Foundation

enum ScheduleAgendaItem: Identifiable {
    case schedule(ScheduleItem)
    case meetup(Meetup)

    var id: String {
        switch self {
        case .schedule(let item): "schedule-" + item.id
        case .meetup(let meetup): "meetup-" + meetup.id
        }
    }

    var time: String {
        switch self {
        case .schedule(let item): item.startTime
        case .meetup(let meetup): meetup.meetupTime
        }
    }
}

struct ScheduleAgendaDay: Identifiable {
    let id: String
    let items: [ScheduleAgendaItem]

    var title: String { items.first.map { FestivalClock.day($0.time) } ?? id }

    static func build(items: [ScheduleItem], meetups: [Meetup], groupID: String?) -> [Self] {
        let scheduled = items.filter { $0.itemType == "performance" || $0.itemType == "break" }
            .map(ScheduleAgendaItem.schedule)
        let planned = meetups.filter { $0.groupId == groupID && $0.status == "planned" }
            .map(ScheduleAgendaItem.meetup)
        var seen = Set<String>()
        let entries = (scheduled + planned).filter { seen.insert($0.id).inserted }
        let grouped = Dictionary(grouping: entries) { FestivalClock.dayKey($0.time) }
        return grouped.keys.sorted().map { day in
            let ordered = (grouped[day] ?? []).sorted { lhs, rhs in
                let start = FestivalClock.date(lhs.time) ?? .distantPast
                let end = FestivalClock.date(rhs.time) ?? .distantPast
                return start == end ? lhs.id < rhs.id : start < end
            }
            return Self(id: day, items: ordered)
        }
    }
}

extension ScheduleItem {
    func sharesGroupEdit(with other: ScheduleItem) -> Bool {
        if id == other.id { return true }
        guard userId != nil, other.userId != nil, itemType == other.itemType else { return false }
        if itemType == "performance" { return performanceId == other.performanceId }
        return itemType == "break" && breakName == other.breakName && breakLocation == other.breakLocation
            && FestivalClock.date(startTime) == FestivalClock.date(other.startTime)
            && FestivalClock.date(endTime) == FestivalClock.date(other.endTime)
    }
}
