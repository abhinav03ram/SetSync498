import Foundation

enum Priority: String, CaseIterable, Identifiable {
    case mustSee = "must_see", interested, skip
    var id: String { rawValue }
    var title: String { switch self { case .mustSee: "Must See"; case .interested: "Interested"; case .skip: "Skip" } }
    var symbol: String { switch self { case .mustSee: "star.fill"; case .interested: "heart"; case .skip: "minus.circle" } }
}
enum PlanScope: String, CaseIterable { case group = "Group", mine = "Mine" }
struct OptionDetails: Decodable, Sendable {
    struct Metrics: Decodable, Sendable {
        let stageChanges: Int?
        let mustSeesCovered: Int?
        let mustSeesTotal: Int?
    }

    struct Member: Decodable, Identifiable, Sendable {
        let userId: String
        let tradeoffs: [String]
        var id: String { userId }
    }

    var items: [ScheduleItem] = []
    var explanation: String? = nil
    var label: String? = nil
    var goal: String? = nil
    var togetherMinutes: Int? = nil
    var missedMustSees: [String]? = nil
    var metrics: Metrics? = nil
    var members: [Member] = []
    /// Per-member differences from the comparison plan, keyed by user ID.
    var changes: [String: OptionChanges] = [:]
}

/// What an option changes for one member, computed by the server from the stored schedules.
struct OptionChanges: Decodable, Equatable, Sendable {
    struct SetChange: Decodable, Equatable, Sendable {
        let performanceId: String
        let artistName: String
        let stageName: String
        let text: String
        var reason: String? = nil
    }
    struct Window: Decodable, Equatable, Sendable { let text: String }
    struct Adjusted: Decodable, Equatable, Sendable {
        let performanceId: String
        let artistName: String
        let before: Window
        let after: Window
        var reason: String? = nil
    }
    struct Replaced: Decodable, Equatable, Sendable { let removed: SetChange; let added: SetChange }
    struct Rest: Decodable, Equatable, Sendable {
        let label: String
        var text: String? = nil
        var before: Window? = nil
        var after: Window? = nil
    }
    struct Requirement: Decodable, Equatable, Sendable, Identifiable {
        let type: String
        let text: String
        let hard: Bool
        let previewOnly: Bool
        var id: String { type + text }
    }

    let baseline: String
    let summary: String
    var added: [SetChange]? = nil
    var removed: [SetChange]? = nil
    var replaced: [Replaced]? = nil
    var adjusted: [Adjusted]? = nil
    var breaksAdded: [Rest]? = nil
    var breaksMoved: [Rest]? = nil
    var breaksRemoved: [Rest]? = nil
    var requirements: [Requirement]? = nil
    var scoreBefore: Double? = nil
    var scoreAfter: Double? = nil

    /// One line per change, in reading order, for the option and explanation screens.
    var lines: [(symbol: String, text: String)] {
        func note(_ reason: String?) -> String { reason.flatMap { $0 == "required" ? nil : " — \($0)" } ?? "" }
        var result: [(String, String)] = []
        result += (added ?? []).map { ("plus.circle", "Adds \($0.artistName) · \($0.stageName) \($0.text)\(note($0.reason))") }
        result += (replaced ?? []).map { ("arrow.left.arrow.right", "Replaces \($0.removed.artistName) with \($0.added.artistName) · \($0.added.stageName) \($0.added.text)") }
        result += (removed ?? []).map { ("minus.circle", "Removes \($0.artistName) · \($0.stageName) \($0.text)\(note($0.reason))") }
        result += (adjusted ?? []).map { ("clock.arrow.circlepath", "\($0.artistName): \($0.before.text) → \($0.after.text)\(note($0.reason))") }
        result += (breaksAdded ?? []).map { ("cup.and.saucer", "Adds \($0.label) \($0.text ?? "")") }
        result += (breaksMoved ?? []).map { ("cup.and.saucer", "Moves \($0.label): \($0.before?.text ?? "") → \($0.after?.text ?? "")") }
        result += (breaksRemoved ?? []).map { ("cup.and.saucer", "Drops \($0.label) \($0.text ?? "")") }
        return result
    }
    var baselineTitle: String {
        switch baseline { case "applied_plan": "Compared with the applied group plan"; case "option": "Compared with the earlier option"; default: "First plan for the group" }
    }
}
extension ScheduleOption {
    func displayName(details: OptionDetails) -> String {
        details.label ?? ScheduleObjective(rawValue: optionType)?.title ?? optionType.replacingOccurrences(of: "_", with: " ").capitalized
    }
}
struct SavedFestival: Codable {
    var savedAt: Date
    var user: User
    var festivals: [Festival]
    var groups: [Group]
    var selectedGroupID: String?
    var performances: [Performance]
    var preferences: [ArtistPreference]
    var members: [GroupMember]
    var schedules: [Schedule]
    var personalItems: [ScheduleItem]
    var meetups: [Meetup]
    var meetupProposals: [MeetupChangeProposal]? = nil
    var browsingFestivalID: String? = nil
    var currentMapID: String? = nil
    var maps: [FestivalMap]? = nil
    var meetupReplies: [String: String]? = nil
    var artistNames: [String: String]
    var stageNames: [String: String]
    var userNames: [String: String]
}
struct TimingIssue: Identifiable {
    let first: ScheduleItem
    let second: ScheduleItem
    let overlap: Bool
    let availableMinutes: Int
    let walkMinutes: Int
    var id: String { first.id + second.id }
}
struct PlanBreakTime {
    var start: Date
    var minutes: Int

    var end: Date? {
        guard minutes > 0, minutes <= 24 * 60 else { return nil }
        return start.addingTimeInterval(TimeInterval(minutes * 60))
    }
}

func accommodateBreaks(in draft: [ScheduleItem], comparedTo original: [ScheduleItem]) -> [ScheduleItem] {
    let changedBreaks = draft.filter { item in
        item.itemType == "break" && !original.contains { $0.matchesPlanItem(item) }
    }
    return changedBreaks.reduce(draft) { items, rest in
        guard let start = FestivalClock.date(rest.startTime), let end = FestivalClock.date(rest.endTime),
              start < end else { return items }
        return items.flatMap { item in
            guard item.itemType == "performance",
                  let arrival = FestivalClock.date(item.startTime), let departure = FestivalClock.date(item.endTime),
                  arrival < end, start < departure else { return [item] }
            var attendance: [ScheduleItem] = []
            if arrival < start {
                attendance.append(item.attending(from: item.startTime, until: rest.startTime))
            }
            if end < departure {
                attendance.append(item.attending(from: rest.endTime, until: item.endTime,
                                                 id: attendance.isEmpty ? item.id : UUID().uuidString))
            }
            return attendance
        }
    }.sorted { FestivalClock.before($0.startTime, $1.startTime) }
}

struct PersonalPlanReview {
    let removed: [ScheduleItem]
    let added: [ScheduleItem]
    let issues: [TimingIssue]
    let blockingIssues: [TimingIssue]

    var canSave: Bool { canSave(allowWalkingConflicts: false) }

    func canSave(allowWalkingConflicts: Bool) -> Bool {
        let hasChanges = !removed.isEmpty || !added.isEmpty
        return hasChanges && !blockingIssues.contains { $0.overlap || !allowWalkingConflicts }
    }

    @MainActor init(original: [ScheduleItem], proposed: [ScheduleItem], performances: [Performance], walkingMinutes: Int) {
        removed = original.filter { old in !proposed.contains { old.matchesPlanItem($0) } }
        added = proposed.filter { new in !original.contains { new.matchesPlanItem($0) } }
            .sorted { FestivalClock.before($0.startTime, $1.startTime) }
        let previous = AppStore.issues(items: original, performances: performances, walkMinutes: walkingMinutes)
        issues = AppStore.issues(items: proposed, performances: performances, walkMinutes: walkingMinutes)
        blockingIssues = issues.filter { issue in
            issue.overlap || !previous.contains {
                !$0.overlap && $0.id == issue.id && $0.availableMinutes <= issue.availableMinutes
            }
        }
    }
}

struct WalkingReplacement: Identifiable {
    let original: ScheduleItem
    let performance: Performance
    let proposed: [ScheduleItem]
    var id: String { original.id + performance.id }

    @MainActor static func options(for issue: TimingIssue, items: [ScheduleItem],
                                   performances: [Performance], walkingMinutes: Int) -> [WalkingReplacement] {
        guard !issue.overlap else { return [] }
        let scheduled = Set(items.compactMap(\.performanceId))
        return [(issue.first, issue.second), (issue.second, issue.first)].flatMap { original, other in
            guard let stage = performances.first(where: { $0.id == other.performanceId })?.stageId else { return [WalkingReplacement]() }
            return performances.compactMap { performance in
                guard performance.stageId == stage, !scheduled.contains(performance.id),
                      original.canReplace(withType: "performance", start: performance.startTime, end: performance.endTime)
                else { return nil }
                let replacement = ScheduleItem(id: original.id, scheduleId: original.scheduleId,
                                               performanceId: performance.id, userId: original.userId,
                                               itemType: "performance", startTime: performance.startTime, endTime: performance.endTime)
                let proposed = items.map { $0.id == original.id ? replacement : $0 }
                let review = PersonalPlanReview(original: items, proposed: proposed, performances: performances,
                                                walkingMinutes: walkingMinutes)
                guard review.canSave, !review.issues.contains(where: { $0.id == issue.id }) else { return nil }
                return WalkingReplacement(original: original, performance: performance, proposed: proposed)
            }
        }
    }
}

extension ScheduleItem {
    var breakDurationMinutes: Int? {
        guard itemType == "break", let start = FestivalClock.date(startTime),
              let end = FestivalClock.date(endTime), end > start else { return nil }
        return Int(end.timeIntervalSince(start) / 60)
    }

    func attending(from start: String, until end: String, id: String? = nil) -> ScheduleItem {
        ScheduleItem(id: id ?? self.id, scheduleId: scheduleId, performanceId: performanceId,
                     userId: userId, itemType: itemType, startTime: start, endTime: end, isInherited: id == nil ? isInherited : nil)
    }

    func attendanceNote(for performance: Performance) -> String? {
        let arrivesLate = FestivalClock.before(performance.startTime, startTime)
        let leavesEarly = FestivalClock.before(endTime, performance.endTime)
        switch (arrivesLate, leavesEarly) {
        case (true, true): return "Arrive late · Leave early"
        case (true, false): return "Arrive late"
        case (false, true): return "Leave early"
        case (false, false): return nil
        }
    }

    func matchesPlanItem(_ other: ScheduleItem) -> Bool {
        id == other.id && performanceId == other.performanceId && itemType == other.itemType &&
            breakName == other.breakName && breakLocation == other.breakLocation && marker == other.marker &&
            FestivalClock.date(startTime) == FestivalClock.date(other.startTime) &&
            FestivalClock.date(endTime) == FestivalClock.date(other.endTime)
    }

    func canReplace(withType type: String, start: String, end: String) -> Bool {
        guard itemType == "performance" || type == "performance" else { return true }
        guard let oldStart = FestivalClock.date(startTime), let oldEnd = FestivalClock.date(endTime),
              let newStart = FestivalClock.date(start), let newEnd = FestivalClock.date(end) else { return false }
        return oldStart < oldEnd && newStart < newEnd && oldStart < newEnd && newStart < oldEnd
    }

    func replacing(with item: ScheduleItem) -> ScheduleItem {
        ScheduleItem(id: id, scheduleId: scheduleId, performanceId: item.performanceId,
                     userId: userId, itemType: item.itemType, startTime: item.startTime,
                     endTime: item.endTime, breakName: item.breakName, breakLocation: item.breakLocation,
                     marker: item.marker, isInherited: isInherited)
    }
}

enum FestivalClock {
    static func before(_ lhs: String, _ rhs: String) -> Bool { (date(lhs) ?? .distantPast) < (date(rhs) ?? .distantPast) }
    /// Timezone of the festival being viewed; every time in the app is shown in it.
    /// AppStore updates it whenever the selected festival changes (only ever on the main actor).
    nonisolated(unsafe) static var zone = TimeZone(identifier: "UTC")!
    /// The festival's zone, or UTC (the backend's default) when it has none or an unknown one.
    static func zone(for festival: Festival?) -> TimeZone {
        festival?.timezone.flatMap(TimeZone.init(identifier:)) ?? TimeZone(identifier: "UTC")!
    }
    static func date(_ value: String) -> Date? {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: value) ?? ISO8601DateFormatter().date(from: value)
    }
    static func iso(_ date: Date) -> String { ISO8601DateFormatter().string(from: date) }
    static func time(_ value: String) -> String {
        guard let date = date(value) else { return value }
        let formatter = DateFormatter(); formatter.timeZone = zone; formatter.dateStyle = .none; formatter.timeStyle = .short
        return formatter.string(from: date)
    }
    static func day(_ value: String) -> String {
        guard let date = date(value) else { return String(value.prefix(10)) }
        let formatter = DateFormatter(); formatter.timeZone = zone; formatter.dateFormat = "EEEE, MMM d"
        return formatter.string(from: date)
    }
    static func range(_ start: String, _ end: String) -> String {
        let endLabel = dayKey(start) == dayKey(end) ? time(end) : day(end) + ", " + time(end)
        return "\(time(start)) – \(endLabel)"
    }
    static func localDay(_ key: String) -> Date? {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = zone
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.date(from: key)
    }
    static func dateTime(_ value: String) -> String {
        guard let date = date(value) else { return value }
        return date.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened, timeZone: zone))
    }
    /// The festival-local calendar day of a timestamp as "yyyy-MM-dd". A set at 20:00 in Detroit is
    /// stored as 01:00 UTC the next day, so the date in the string itself can be the wrong day.
    static func dayKey(_ value: String) -> String {
        guard let date = date(value) else { return String(value.prefix(10)) }
        let formatter = DateFormatter(); formatter.timeZone = zone; formatter.locale = Locale(identifier: "en_US_POSIX"); formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }
    /// `hour`:00 festival-local time on the festival-local day of `value`.
    static func at(hour: Int, onDayOf value: String) -> Date? {
        guard let date = date(value) else { return nil }
        var calendar = Calendar(identifier: .gregorian); calendar.timeZone = zone
        return calendar.date(bySettingHour: hour, minute: 0, second: 0, of: date)
    }
    /// The zone's everyday name, e.g. "Eastern Time" or "Pacific Time".
    static var zoneName: String { zone.localizedName(for: .generic, locale: .current) ?? zone.identifier }
}
extension String {
    var shortID: String { String(suffix(6)) }
    var nonempty: String? { trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : trimmingCharacters(in: .whitespacesAndNewlines) }
}

// Generated options contain preview rows without persisted item/schedule IDs.
// Persisted ScheduleItem remains strict; only the option payload accepts preview rows.
private struct PreviewItem: Decodable {
    let id: String?
    let scheduleId: String?
    let performanceId: String?
    let userId: String?
    let itemType: String
    let startTime: String
    let endTime: String
    let label: String?
    let breakName: String?
    let breakLocation: String?
    let location: String?
    let marker: MapMarker?
    var item: ScheduleItem {
        ScheduleItem(
            id: id ?? "preview-\(performanceId ?? itemType)-\(startTime)-\(endTime)-\(userId ?? "group")",
            scheduleId: scheduleId ?? "", performanceId: performanceId, userId: userId, itemType: itemType,
            startTime: startTime, endTime: endTime, breakName: breakName ?? (itemType == "performance" ? nil : label),
            breakLocation: breakLocation ?? (itemType == "performance" ? nil : location), marker: marker
        )
    }
}
extension OptionDetails {
    private enum CodingKeys: String, CodingKey {
        case items, explanation, summary, label, goal, togetherMinutes, missedMustSees, metrics, members, changes
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        items = try c.decodeIfPresent([PreviewItem].self, forKey: .items)?.map(\.item) ?? []
        explanation = try c.decodeIfPresent(String.self, forKey: .explanation) ?? c.decodeIfPresent(String.self, forKey: .summary)
        label = try c.decodeIfPresent(String.self, forKey: .label)
        goal = try c.decodeIfPresent(String.self, forKey: .goal)
        togetherMinutes = try c.decodeIfPresent(Int.self, forKey: .togetherMinutes)
        missedMustSees = try c.decodeIfPresent([String].self, forKey: .missedMustSees)
        metrics = try c.decodeIfPresent(Metrics.self, forKey: .metrics)
        members = try c.decodeIfPresent([Member].self, forKey: .members) ?? []
        // Older stored options have no change explanations; they still decode.
        changes = (try? c.decodeIfPresent([String: OptionChanges].self, forKey: .changes)) ?? [:]
    }
}
