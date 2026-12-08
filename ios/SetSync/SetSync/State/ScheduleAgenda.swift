import Foundation

enum ScheduleAgendaItem: Identifiable {
    case schedule(ScheduleItem)
    case meetup(Meetup)
    /// Two or more overlapping entries: the group is in different places at once.
    case split([ScheduleItem])

    var id: String {
        switch self {
        case .schedule(let item): "schedule-" + item.id
        case .meetup(let meetup): "meetup-" + meetup.id
        case .split(let items): "split-" + items.map(\.id).joined(separator: "+")
        }
    }

    var time: String {
        switch self {
        case .schedule(let item): item.startTime
        case .meetup(let meetup): meetup.meetupTime
        case .split(let items): items.first?.startTime ?? ""
        }
    }
}

struct ScheduleAgendaDay: Identifiable {
    let id: String
    let items: [ScheduleAgendaItem]

    var title: String { items.first.map { FestivalClock.day($0.time) } ?? id }

    /// - Parameter splits: collapse overlapping entries into `.split` blocks (the group view).
    static func build(items: [ScheduleItem], meetups: [Meetup], groupID: String?, splits: Bool = false) -> [Self] {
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
            return Self(id: day, items: splits ? collapseOverlaps(ordered) : ordered)
        }
    }

    /// Chains entries whose times overlap into one block, so a set that overlaps one which
    /// overlaps a third all land together. Meetups inside a block follow it.
    static func collapseOverlaps(_ ordered: [ScheduleAgendaItem]) -> [ScheduleAgendaItem] {
        var result: [ScheduleAgendaItem] = [], block: [ScheduleItem] = [], held: [ScheduleAgendaItem] = []
        var blockEnd: Date?
        func flush() {
            if block.count > 1 { result.append(.split(block)) } else if let only = block.first { result.append(.schedule(only)) }
            result += held
            block = []; held = []; blockEnd = nil
        }
        for entry in ordered {
            guard case .schedule(let item) = entry else {
                if block.isEmpty { result.append(entry) } else { held.append(entry) }
                continue
            }
            let start = FestivalClock.date(item.startTime) ?? .distantPast
            let end = FestivalClock.date(item.endTime) ?? start
            if let current = blockEnd, start < current {
                block.append(item); blockEnd = max(current, end)
            } else {
                flush(); block = [item]; blockEnd = end
            }
        }
        flush()
        return result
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
