import Foundation

enum Priority: String, CaseIterable, Identifiable {
    case mustSee = "must_see", interested, skip
    var id: String { rawValue }
    var title: String { switch self { case .mustSee: "Must See"; case .interested: "Interested"; case .skip: "Skip" } }
    var symbol: String { switch self { case .mustSee: "star.fill"; case .interested: "heart"; case .skip: "minus.circle" } }
}
enum PlanScope: String, CaseIterable { case group = "Group", mine = "Mine" }
struct OptionDetails: Decodable, Sendable {
    var items: [ScheduleItem] = []
    var explanation: String? = nil
    var togetherMinutes: Int? = nil
    var missedMustSees: [String]? = nil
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
    static func range(_ start: String, _ end: String) -> String { "\(time(start)) – \(time(end))" }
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
    var item: ScheduleItem {
        ScheduleItem(id: id ?? "preview-\(performanceId ?? itemType)-\(startTime)-\(userId ?? "group")", scheduleId: scheduleId ?? "", performanceId: performanceId, userId: userId, itemType: itemType, startTime: startTime, endTime: endTime)
    }
}
extension OptionDetails {
    private enum CodingKeys: String, CodingKey { case items, explanation, summary, togetherMinutes, missedMustSees }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        items = try c.decodeIfPresent([PreviewItem].self, forKey: .items)?.map(\.item) ?? []
        explanation = try c.decodeIfPresent(String.self, forKey: .explanation) ?? c.decodeIfPresent(String.self, forKey: .summary)
        togetherMinutes = try c.decodeIfPresent(Int.self, forKey: .togetherMinutes)
        missedMustSees = try c.decodeIfPresent([String].self, forKey: .missedMustSees)
    }
}
