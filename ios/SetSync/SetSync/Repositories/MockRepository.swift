import Foundation
import CoreGraphics
import CoreText
import ImageIO
import UniformTypeIdentifiers

/// Stateful, explicitly selected demo service. Never used as an API error fallback.
actor MockRepository: SetSyncRepository {
    nonisolated let isDemo = true
    private var tables: [String: [[String: Any]]] = DemoFixture.tables()
    private var maps: [String: [FestivalMap]] = [DemoFixture.festivalID: [DemoFixture.sampleMap]]
    func festivalMap(festivalID: String, revision: String?) async throws -> FestivalMap? {
        if let revision { return maps[festivalID]?.first { $0.id == revision } }
        return maps[festivalID]?.last
    }
    func uploadFestivalMap(festivalID: String, upload: MapImageUpload) async throws {
        guard tables["festivals"]?.contains(where: {
            $0["id"] as? String == festivalID && $0["created_by"] as? String == DemoFixture.userID
        }) == true else { throw APIError(code: "demo", message: "Only the festival creator can upload its map.") }
        maps[festivalID, default: []].append(FestivalMap(id: UUID().uuidString, festivalId: festivalID,
                                                        contentType: upload.contentType, data: upload.data))
        for index in tables["proposals", default: []].indices {
            let proposal = tables["proposals"]![index]
            let marker = self.marker(proposal["proposed_marker"])
            if proposal["status"] as? String == "pending", marker != self.marker(proposal["original_marker"]),
               maps[festivalID]?.contains(where: { $0.id == marker?.mapId }) == true {
                tables["proposals"]![index]["is_current"] = false
            }
        }
    }
    private func marker(_ value: Any?) -> MapMarker? {
        guard let value = value as? [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: value) else { return nil }
        return try? APIClient.decoder().decode(MapMarker.self, from: data)
    }
    func setToken(_ token: String?) {}
    func reset(_ scenario: DemoScenario) {
        tables = DemoFixture.tables()
        maps = [DemoFixture.festivalID: [DemoFixture.sampleMap]]
        if scenario == .noGroup { tables["groups"] = []; tables["members"] = []; tables["schedules"] = []; tables["meetups"] = []; tables["proposals"] = []; return }
        if scenario == .noPlan { tables["schedules"] = []; tables["meetups"] = []; tables["proposals"] = []; return }
        if scenario == .walking || scenario == .overlap {
            let indices = scenario == .walking ? [41,42,43,47] : [40,41,47]
            var items = indices.enumerated().map { offset, index -> [String: Any] in
                let performance = tables["performances"]!.first { $0["id"] as? String == DemoFixture.id(index) }!
                return ["id": DemoFixture.id(200+offset), "schedule_id": DemoFixture.scheduleID, "performance_id": performance["id"]!, "user_id": DemoFixture.userID, "item_type": "performance", "start_time": performance["start_time"]!, "end_time": performance["end_time"]!]
            }
            if scenario == .overlap { items.append(DemoFixture.item(210, DemoFixture.scheduleID, performance: nil, start: "18:00", end: "18:30")) }
            tables["personal-" + DemoFixture.scheduleID] = items
        }
        if scenario == .split {
            let sid = DemoFixture.scheduleID
            // Harbor (20:00) stays on the shared agenda, but nobody's plan keeps it.
            tables["schedules"]![0]["items"] = DemoFixture.planItems(schedule: sid) + [DemoFixture.item(73, sid, performance: DemoFixture.id(46), start: "20:00", end: "20:40")]
            for (member, items) in DemoFixture.splitPlans(schedule: sid) {
                tables[member == DemoFixture.userID ? "personal-" + sid : "personal-\(sid)-\(member)"] = items
            }
        }
    }

    /// Mirrors the server's `group_attendance`: one entry per set or break someone still attends.
    private func attendance(for schedule: [String: Any], group: String) -> [[String: Any]] {
        guard let scheduleID = schedule["id"] as? String else { return [] }
        let attendable = { (item: [String: Any]) in ["performance", "break"].contains(item["item_type"] as? String ?? "") }
        let shared = (schedule["items"] as? [[String: Any]] ?? []).filter(attendable)
        func key(_ item: [String: Any]) -> String {
            if item["item_type"] as? String == "performance" { return "p:" + (item["performance_id"] as? String ?? "") }
            let time = { (field: String) in FestivalClock.date(item[field] as? String ?? "")?.timeIntervalSince1970 ?? 0 }
            return "b:\(item["break_name"] as? String ?? "")|\(item["break_location"] as? String ?? "")|\(time("start_time"))|\(time("end_time"))"
        }
        var entries: [(key: String, row: [String: Any], attendees: [String])] = []
        let members = tables["members", default: []].filter { $0["group_id"] as? String == group }.compactMap { $0["user_id"] as? String }
        for member in members {
            let table = member == DemoFixture.userID ? "personal-" + scheduleID : "personal-\(scheduleID)-\(member)"
            for item in (tables[table] ?? inheritedAgenda(shared, for: member)).filter(attendable) {
                let k = key(item)
                if let index = entries.firstIndex(where: { $0.key == k }) {
                    var row = entries[index].row
                    if FestivalClock.before(item["start_time"] as? String ?? "", row["start_time"] as? String ?? "") { row["start_time"] = item["start_time"] }
                    if FestivalClock.before(row["end_time"] as? String ?? "", item["end_time"] as? String ?? "") { row["end_time"] = item["end_time"] }
                    entries[index].row = row
                    if !entries[index].attendees.contains(member) { entries[index].attendees.append(member) }
                } else {
                    let base = shared.first { key($0) == k }
                    var row = base ?? item
                    row["start_time"] = item["start_time"]; row["end_time"] = item["end_time"]
                    row["user_id"] = NSNull(); row["is_inherited"] = base != nil
                    entries.append((k, row, [member]))
                }
            }
        }
        return entries.map { entry in
            var row = entry.row
            row["attendee_ids"] = entry.attendees
            return row
        }.sorted { FestivalClock.before($0["start_time"] as? String ?? "", $1["start_time"] as? String ?? "") }
    }

    private func withAttendance(_ schedule: [String: Any], group: String) -> [String: Any] {
        var schedule = schedule
        schedule["attendance"] = attendance(for: schedule, group: group)
        return schedule
    }
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T {
        let result = try route(request)
        if T.self == EmptyResponse.self { return EmptyResponse() as! T }
        let data = try JSONSerialization.data(withJSONObject: result, options: [.fragmentsAllowed])
        return try APIClient.decoder().decode(T.self, from: data)
    }
    /// Published rows (no group_id) are shared; a group's additions are visible to that group only.
    private static func visible(_ row: [String: Any], to group: String?) -> Bool {
        guard let owner = row["group_id"] as? String else { return true }
        return owner == group
    }
    /// Mirrors the server: a stage can't host two sets at once, nor an artist play two.
    private static func clash(_ set: [String: Any], in lineup: [[String: Any]]) -> String? {
        guard let start = FestivalClock.date(set["start_time"] as? String ?? ""), let end = FestivalClock.date(set["end_time"] as? String ?? "") else { return "Enter a start and end time" }
        guard end > start else { return "End time must be after start time." }
        for other in lineup where other["id"] as? String != set["id"] as? String {
            guard let s = FestivalClock.date(other["start_time"] as? String ?? ""), let e = FestivalClock.date(other["end_time"] as? String ?? ""), s < end, e > start else { continue }
            let when = FestivalClock.range(other["start_time"] as? String ?? "", other["end_time"] as? String ?? "")
            if other["stage_id"] as? String == set["stage_id"] as? String { return "\(other["stage_name"] as? String ?? "That stage") already has \(other["artist_name"] as? String ?? "a set") from \(when)" }
            if other["artist_id"] as? String == set["artist_id"] as? String { return "\(other["artist_name"] as? String ?? "That artist") is already playing \(other["stage_name"] as? String ?? "another stage") from \(when)" }
        }
        return nil
    }

    private func revisionChanges(from previous: [[String: Any]], to current: [[String: Any]], copies: [String: String]) -> [[String: Any]] {
        func date(_ item: [String: Any], _ field: String) -> Date? {
            FestivalClock.date(item[field] as? String ?? "")
        }
        func snapshot(_ item: [String: Any]) -> [String: Any] {
            let performance = tables["performances"]?.first { $0["id"] as? String == item["performance_id"] as? String }
            return ["label": performance?["artist_name"] ?? item["break_name"] ?? (item["item_type"] as? String ?? "Event").capitalized,
                    "stage": performance?["stage_name"] ?? NSNull(), "location": item["break_location"] ?? NSNull(),
                    "start_time": item["start_time"] ?? "", "end_time": item["end_time"] ?? "",
                    "marker": item["marker"] ?? NSNull()]
        }
        var remaining = current
        var removed: [[String: Any]] = []
        for old in previous {
            if let index = remaining.firstIndex(where: {
                $0["item_type"] as? String == old["item_type"] as? String &&
                $0["performance_id"] as? String == old["performance_id"] as? String &&
                $0["break_name"] as? String == old["break_name"] as? String &&
                $0["break_location"] as? String == old["break_location"] as? String &&
                marker($0["marker"]) == marker(old["marker"]) &&
                date($0, "start_time") == date(old, "start_time") && date($0, "end_time") == date(old, "end_time")
            }) {
                remaining.remove(at: index)
            } else {
                removed.append(old)
            }
        }
        var changes: [[String: Any]] = removed.map { old in
            let oldID = old["id"] as? String ?? ""
            guard let index = remaining.firstIndex(where: { $0["id"] as? String == (copies[oldID] ?? oldID) }) else {
                return ["before": snapshot(old)]
            }
            return ["before": snapshot(old), "after": snapshot(remaining.remove(at: index))]
        }
        changes.append(contentsOf: remaining.map { ["after": snapshot($0)] })
        return changes
    }

    private func validateAgendaItem(_ item: [String: Any], previous: [String: Any]?,
                                    festivalID: String, groupID: String) throws {
        func invalid(_ message: String) -> APIError { APIError(code: "422", message: message) }
        guard let start = FestivalClock.date(item["start_time"] as? String ?? ""),
              let end = FestivalClock.date(item["end_time"] as? String ?? ""), start < end else {
            throw invalid("Every event must end after it starts.")
        }
        if item["item_type"] as? String == "performance" {
            guard let performanceID = item["performance_id"] as? String,
                  let performance = tables["performances"]?.first(where: {
                      $0["id"] as? String == performanceID && $0["festival_id"] as? String == festivalID && Self.visible($0, to: groupID)
                  }),
                  let officialStart = FestivalClock.date(performance["start_time"] as? String ?? ""),
                  let officialEnd = FestivalClock.date(performance["end_time"] as? String ?? ""),
                  officialStart <= start, end <= officialEnd else {
                throw invalid("Choose a performance from this festival and keep attendance within its official times.")
            }
        }
        if let value = item["marker"], !(value is NSNull) {
            guard item["item_type"] as? String == "break", let pin = marker(value),
                  (0...1).contains(pin.x), (0...1).contains(pin.y),
                  pin.mapId == maps[festivalID]?.last?.id || pin == marker(previous?["marker"]) else {
                throw invalid("Select a break marker on the current festival map.")
            }
        }
    }

    private func inheritedAgenda(_ items: [[String: Any]], for userID: String) -> [[String: Any]] {
        let assigned = items.filter { $0["user_id"] as? String == userID }
        let shared = items.filter { item in
            guard item["user_id"] as? String == nil else { return false }
            return !assigned.contains { other in
                FestivalClock.before(item["start_time"] as? String ?? "", other["end_time"] as? String ?? "") &&
                    FestivalClock.before(other["start_time"] as? String ?? "", item["end_time"] as? String ?? "")
            }
        }
        return (assigned + shared).map { item in
            var inherited = item
            inherited["is_inherited"] = true
            return inherited
        }
    }

    private func deactivateSchedules(in group: String, except scheduleID: String? = nil) {
        for index in tables["schedules", default: []].indices {
            let row = tables["schedules"]![index]
            guard row["group_id"] as? String == group, row["id"] as? String != scheduleID,
                  row["is_active"] as? Bool == true else { continue }
            tables["schedules"]![index]["is_active"] = false
            tables["schedules"]![index]["revision"] = (row["revision"] as? Int ?? 0) + 1
        }
    }

    private func validateGroupAgenda(previous: [[String: Any]], proposed: [[String: Any]], groupID: String,
                                     walkingMinutes: Int, allowWalkingConflicts: Bool) throws {
        let decoder = APIClient.decoder()
        let before = try decoder.decode([ScheduleItem].self, from: JSONSerialization.data(withJSONObject: previous))
        let after = try decoder.decode([ScheduleItem].self, from: JSONSerialization.data(withJSONObject: proposed))
        let lineup = try decoder.decode([Performance].self,
            from: JSONSerialization.data(withJSONObject: tables["performances", default: []]))
        let originals = Dictionary(uniqueKeysWithValues: before.map { ($0.id, $0) })
        for item in after {
            guard let old = originals[item.id],
                  old.itemType != item.itemType || old.performanceId != item.performanceId else { continue }
            guard old.canReplace(withType: item.itemType, start: item.startTime, end: item.endTime) else {
                throw APIError(code: "422", message: "A replacement involving a performance must overlap the original event.")
            }
        }
        var checked = Set<String>()
        for item in before where item.userId != nil && !checked.contains(item.id) {
            let cohort = before.filter { $0.sharesGroupEdit(with: item) }
            checked.formUnion(cohort.map(\.id))
            let changes = cohort.map { original in
                (original, after.first { $0.id == original.id })
            }.filter { old, new in
                new.map { !old.matchesPlanItem($0) } ?? true
            }
            guard let first = changes.first else { continue }
            guard changes.count == cohort.count, changes.allSatisfy({ change in
                guard let a = first.1, let b = change.1 else { return first.1 == nil && change.1 == nil }
                return a.matchesPlanItem(a.replacing(with: b))
            }) else {
                throw APIError(code: "422", message: "Apply changes to the entire split plan entry together.")
            }
        }
        let members = tables["members", default: []].compactMap { row in
            row["group_id"] as? String == groupID ? row["user_id"] as? String : nil
        }
        for member in members {
            let original = before.filter { $0.userId == nil || $0.userId == member }
            let updated = after.filter { $0.userId == nil || $0.userId == member }
            let prior = AppStore.issues(items: original, performances: lineup, walkMinutes: walkingMinutes)
            for issue in AppStore.issues(items: updated, performances: lineup, walkMinutes: walkingMinutes) {
                if prior.contains(where: { $0.id == issue.id && $0.overlap == issue.overlap && $0.availableMinutes <= issue.availableMinutes }) {
                    continue
                }
                if issue.overlap { throw APIError(code: "422", message: "Schedule conflict: events overlap.") }
                if !allowWalkingConflicts {
                    throw APIError(code: "422", message: "Walking time warning: allow more time between stages.")
                }
            }
        }
    }

    private func route(_ r: APIRequest) throws -> Any {
        let parts = r.path.split(separator: "/").map(String.init)
        let body: [String: Any]
        if let data = r.body { body = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:] } else { body = [:] }
        let id = UUID().uuidString
        let now = FestivalClock.iso(Date())
        func fail(_ text: String) -> APIError { APIError(code: "demo", message: text) }
        func rows(_ table: String, _ key: String, _ value: String) -> [[String: Any]] { tables[table, default: []].filter { $0[key] as? String == value } }
        func one(_ table: String, _ key: String, _ value: String) throws -> [String: Any] {
            guard let row = rows(table, key, value).first else { throw fail("Not found in demo") }; return row
        }
        if r.path == "auth/login" || r.path == "auth/register" {
            var user = tables["users"]![0]
            if r.path.hasSuffix("register") { user["name"] = body["name"]; user["email"] = body["email"]; tables["users"]![0] = user }
            return ["access_token": "demo-session", "token_type": "bearer", "user": user]
        }
        if r.path == "users/me" { return tables["users"]![0] }
        if r.path == "festivals" {
            if r.method == "POST" { var row = body; row["id"] = id; row["created_by"] = DemoFixture.userID; tables["festivals", default: []].append(row); return row }
            return tables["festivals"]!
        }
        if parts.first == "festivals", parts.count >= 2 {
            if parts.count == 2 {
                guard let index = tables["festivals"]?.firstIndex(where: { $0["id"] as? String == parts[1] }) else {
                    throw fail("Festival not found")
                }
                if r.method == "PATCH" {
                    guard tables["festivals"]![index]["created_by"] as? String == DemoFixture.userID else {
                        throw APIError(code: "403", message: "Only the festival creator can edit its location.")
                    }
                    if let location = body["location"] { tables["festivals"]![index]["location"] = location }
                }
                return tables["festivals"]![index]
            }
            // Like the server: the published lineup only, never a group's additions.
            return rows("performances", "festival_id", parts[1]).filter { Self.visible($0, to: nil) }
        }
        if r.path == "performances/search" {
            let q = r.query["q", default: ""].lowercased()
            return tables["performances", default: []].filter { row in
                Self.visible(row, to: r.query["group_id"]) && (r.query["festival_id"] == nil || row["festival_id"] as? String == r.query["festival_id"]) && ((row["artist_name"] as? String ?? "").lowercased().contains(q) || (row["stage_name"] as? String ?? "").lowercased().contains(q))
            }
        }
        if r.path == "artists" {
            if r.method == "POST" {
                guard let name = (body["name"] as? String)?.nonempty else { throw fail("Artist name can't be blank") }
                if let found = tables["artists", default: []].first(where: { ($0["name"] as? String ?? "").lowercased() == name.lowercased() }) { return found }
                let row: [String: Any] = ["id": id, "name": name, "spotify_id": NSNull()]
                tables["artists", default: []].append(row); return row
            }
            let q = r.query["q", default: ""].trimmingCharacters(in: .whitespaces).lowercased()
            return tables["artists", default: []].filter { ($0["name"] as? String ?? "").lowercased().contains(q) }
                .sorted { a, b in
                    let (x, y) = ((a["name"] as? String ?? "").lowercased(), (b["name"] as? String ?? "").lowercased())
                    return (x.hasPrefix(q) ? 0 : 1, x) < (y.hasPrefix(q) ? 0 : 1, y)
                }
        }
        if r.path == "groups" {
            if r.method == "POST" {
                var row = body; row["id"] = id; row["creator_id"] = DemoFixture.userID; row["created_at"] = now
                tables["groups", default: []].append(row)
                tables["members", default: []].append(["group_id": id, "user_id": DemoFixture.userID, "joined_at": now, "name": "Alex"])
                return row
            }
            return tables["groups"]!
        }
        if r.path == "invitations" { return rows("invitations", "invited_user_id", DemoFixture.userID) }
        if parts.first == "invitations", parts.count == 3 {
            guard let index = tables["invitations"]?.firstIndex(where: { $0["id"] as? String == parts[1] }) else { throw fail("Invitation not found") }
            tables["invitations"]![index]["status"] = parts[2] == "accept" ? "accepted" : "rejected"
            let row = tables["invitations"]![index]
            if parts[2] == "accept" { tables["members", default: []].append(["group_id": row["group_id"]!, "user_id": DemoFixture.userID, "joined_at": now, "name": "Alex"]) }
            return row
        }
        if parts.first == "spotify" {
            if parts.last == "imported" { return tables["spotify-imported", default: []] }
            if parts.last == "import" {
                let ids = body["artist_ids"] as? [String] ?? []
                let saved = DemoFixture.artists.sorted { $0.key < $1.key }.filter { ids.contains("demo-" + $0.key.shortID) }.map { ["id": $0.key, "name": $0.value, "spotify_id": "demo-" + $0.key.shortID] }
                var collection = tables["spotify-imported", default: []]
                for artist in saved where !collection.contains(where: { $0["id"] as? String == artist["id"] }) { collection.append(artist) }
                tables["spotify-imported"] = collection
                return saved
            }
            if parts.last == "status" { return ["connected": true] }
            if parts.last == "connect" { return ["authorization_url": "https://accounts.spotify.com/authorize"] }
            if parts.last == "callback" { return ["explanation": "Demo Spotify connection ready"] }
            return DemoFixture.artists.sorted { $0.key < $1.key }.prefix(5).map { ["id": $0.key, "name": $0.value, "spotify_id": "demo-" + $0.key.shortID] }
        }
        guard parts.first == "groups", parts.count >= 2 else { throw fail("Demo operation unavailable") }
        let group = parts[1]
        if parts.count == 2 { return try one("groups", "id", group) }
        let area = parts[2]
        switch area {
        case "performances":
            let festival = try one("groups", "id", group)["festival_id"] as? String ?? ""
            if parts.count == 3, r.method == "GET" { return rows("performances", "festival_id", festival).filter { Self.visible($0, to: group) } }
            var row: [String: Any] = [:]
            var index: Int?
            if parts.count == 4 {
                index = tables["performances"]?.firstIndex(where: { $0["id"] as? String == parts[3] && Self.visible($0, to: group) })
                guard let index else { throw fail("Performance not found") }
                guard tables["performances"]![index]["group_id"] as? String == group else { throw fail("Published festival performances can't be changed; only ones your group added can") }
                if r.method == "DELETE" {
                    tables["performances"]!.remove(at: index)
                    for key in tables.keys where key.hasPrefix("personal-") { tables[key]!.removeAll { $0["performance_id"] as? String == parts[3] } }
                    for i in tables["schedules", default: []].indices { tables["schedules"]![i]["items"] = (tables["schedules"]![i]["items"] as? [[String: Any]] ?? []).filter { $0["performance_id"] as? String != parts[3] } }
                    return NSNull()
                }
                row = tables["performances"]![index]
            } else {
                row = ["id": id, "festival_id": festival, "group_id": group, "created_by": DemoFixture.userID]
            }
            row.merge(body) { _, new in new }
            let artist = row["artist_id"] as? String ?? "", stage = row["stage_id"] as? String ?? ""
            guard let stageRow = tables["stages", default: []].first(where: { $0["id"] as? String == stage && Self.visible($0, to: group) }) else { throw fail("Stage must be on this group's festival lineup") }
            guard let artistRow = tables["artists", default: []].first(where: { $0["id"] as? String == artist }) else { throw fail("Artist not found") }
            if let clash = Self.clash(row, in: rows("performances", "festival_id", festival).filter { Self.visible($0, to: group) }) { throw fail(clash) }
            row["artist_name"] = artistRow["name"]; row["stage_name"] = stageRow["name"]
            if let index { tables["performances"]![index] = row } else { tables["performances", default: []].append(row) }
            return row
        case "stages":
            let festival = try one("groups", "id", group)["festival_id"] as? String ?? ""
            let visibleStages = rows("stages", "festival_id", festival).filter { Self.visible($0, to: group) }
            if parts.count == 3, r.method == "GET" { return visibleStages.sorted { ($0["name"] as? String ?? "") < ($1["name"] as? String ?? "") } }
            func taken(_ name: String, except: String?) -> Bool { visibleStages.contains { ($0["name"] as? String ?? "").lowercased() == name.lowercased() && $0["id"] as? String != except } }
            if parts.count == 3 {
                guard let name = (body["name"] as? String)?.nonempty else { throw fail("Stage name can't be blank") }
                guard !taken(name, except: nil) else { throw fail("There is already a stage named \(name)") }
                let row: [String: Any] = ["id": id, "festival_id": festival, "name": name, "location": body["location"] ?? NSNull(), "group_id": group, "created_by": DemoFixture.userID]
                tables["stages", default: []].append(row); return row
            }
            guard let index = tables["stages"]?.firstIndex(where: { $0["id"] as? String == parts[3] && Self.visible($0, to: group) }) else { throw fail("Stage not found") }
            guard tables["stages"]![index]["group_id"] as? String == group else { throw fail("Published festival stages can't be changed; only ones your group added can") }
            if r.method == "DELETE" {
                let used = rows("performances", "stage_id", parts[3]).count
                guard used == 0 else { throw fail("Move or delete the \(used) performance\(used == 1 ? "" : "s") on this stage first") }
                tables["stages"]!.remove(at: index); return NSNull()
            }
            if let name = (body["name"] as? String)?.nonempty {
                guard !taken(name, except: parts[3]) else { throw fail("There is already a stage named \(name)") }
                tables["stages"]![index]["name"] = name
            }
            return tables["stages"]![index]
        case "meetup-proposals":
            if parts.count == 3 { return rows("proposals", "group_id", group) }
            guard parts.last == "respond", let index = tables["proposals"]?.firstIndex(where: { $0["id"] as? String == parts[3] && $0["group_id"] as? String == group }) else { throw fail("Proposal not found") }
            var proposal = tables["proposals"]![index]
            var votes = proposal["votes"] as! [[String: Any]]
            guard let voter = votes.firstIndex(where: { $0["user_id"] as? String == DemoFixture.userID }) else { throw fail("Not eligible to vote") }
            let response = body["response"] as? String ?? ""
            guard ["accepted", "rejected"].contains(response) else { throw fail("Invalid response") }
            if proposal["status"] as? String != "pending" {
                if votes[voter]["response"] as? String == response { return proposal }
                throw fail("Proposal already resolved")
            }
            guard proposal["is_current"] as? Bool == true else { throw fail("The map or meetup changed. Create a new proposal.") }
            guard votes[voter]["response"] as? String == "pending" else { throw fail("Vote already submitted") }
            votes[voter]["response"] = response; votes[voter]["responded_at"] = now; votes[voter]["note"] = body["note"] ?? NSNull()
            proposal["votes"] = votes
            if response == "rejected" { proposal["status"] = "rejected"; proposal["resolved_at"] = now }
            else if votes.allSatisfy({ $0["response"] as? String == "accepted" }) {
                proposal["status"] = "accepted"; proposal["resolved_at"] = now
                if let meetup = tables["meetups"]?.firstIndex(where: { $0["id"] as? String == proposal["meetup_id"] as? String }) {
                    tables["meetups"]![meetup]["location"] = proposal["proposed_location"]
                    tables["meetups"]![meetup]["meetup_time"] = proposal["proposed_meetup_time"]
                    tables["meetups"]![meetup]["marker"] = proposal["proposed_marker"]
                    tables["meetups"]![meetup].removeValue(forKey: "my_response")
                    tables["meetups"]![meetup]["accepted_count"] = 0
                    tables["meetups"]![meetup]["member_responses"] = [String: String]()
                }
            }
            proposal["is_current"] = proposal["status"] as? String == "pending"
            tables["proposals"]![index] = proposal; return proposal
        case "members":
            if r.method == "DELETE", parts.count == 4 { tables["members"]?.removeAll { $0["group_id"] as? String == group && $0["user_id"] as? String == parts[3] }; return NSNull() }
            return rows("members", "group_id", group)
        case "invitations":
            // Mirror the server: find the demo person by email, or fail like a 404.
            let email = (body["email"] as? String ?? "").trimmingCharacters(in: .whitespaces).lowercased()
            guard let invitee = DemoFixture.people.keys.first(where: { DemoFixture.email($0) == email }) else { throw fail("No SetSync account uses that email. Ask your friend to sign up first.") }
            var row = body; row.removeValue(forKey: "email"); row["invited_user_id"] = invitee; row["invited_user_name"] = DemoFixture.people[invitee]; row["id"] = id; row["group_id"] = group; row["invited_by"] = DemoFixture.userID; row["status"] = "pending"; row["created_at"] = now
            tables["invitations", default: []].append(row); return row
        case "preferences":
            if parts.count == 3 { return rows("preferences", "group_id", group) }
            tables["preferences"]?.removeAll { $0["group_id"] as? String == group && $0["user_id"] as? String == DemoFixture.userID && $0["artist_id"] as? String == parts[3] }
            if r.method == "DELETE" { return NSNull() }
            var row = body; row["id"] = id; row["group_id"] = group; row["user_id"] = DemoFixture.userID; row["artist_id"] = parts[3]
            tables["preferences", default: []].append(row); return row
        case "schedules":
            if parts.count == 5 {
                guard let index = tables["schedules"]?.firstIndex(where: {
                    $0["id"] as? String == parts[3] && $0["group_id"] as? String == group
                }) else { throw APIError(code: "404", message: "Schedule not found in this group.") }
                let scheduleID = parts[3]
                let historyKey = "group-history-" + scheduleID
                if parts[4] == "history", r.method == "GET" { return tables[historyKey, default: []] }
                guard parts[4] == "agenda", r.method == "PATCH" else { throw fail("Demo operation unavailable") }
                let groupRow = try one("groups", "id", group)
                guard groupRow["creator_id"] as? String == DemoFixture.userID else {
                    throw APIError(code: "403", message: "Only the group organizer can edit this plan.")
                }
                var schedule = tables["schedules"]![index]
                let revision = schedule["revision"] as? Int ?? 0
                guard schedule["is_active"] as? Bool == true, body["expected_revision"] as? Int == revision else {
                    throw APIError(code: "409", message: "The group plan changed. Reload and review the latest version.")
                }
                guard let festivalID = groupRow["festival_id"] as? String,
                      let submitted = body["items"] as? [[String: Any]] else { throw fail("Invalid group agenda.") }
                let previous = schedule["items"] as? [[String: Any]] ?? []
                let editable = previous.filter { $0["item_type"] as? String != "meetup" }
                var seen = Set<String>()
                let items = try submitted.map { item -> [String: Any] in
                    guard let itemID = item["id"] as? String, seen.insert(itemID).inserted,
                          item["user_id"] == nil, item["schedule_id"] == nil,
                          ["performance", "break"].contains(item["item_type"] as? String ?? "") else {
                        throw fail("Invalid group agenda item.")
                    }
                    let old = editable.first { $0["id"] as? String == itemID }
                    try validateAgendaItem(item, previous: old, festivalID: festivalID, groupID: group)
                    var row = item
                    row["schedule_id"] = scheduleID
                    row["user_id"] = old?["user_id"] ?? NSNull()
                    return row
                }
                let changes = revisionChanges(from: editable, to: items, copies: [:])
                guard !changes.isEmpty else { return withAttendance(schedule, group: group) }
                try validateGroupAgenda(previous: editable, proposed: items, groupID: group,
                    walkingMinutes: max(10, body["walking_minutes"] as? Int ?? 10),
                    allowWalkingConflicts: body["allow_walking_conflicts"] as? Bool == true)
                schedule["revision"] = revision + 1
                schedule["items"] = items + previous.filter { $0["item_type"] as? String == "meetup" }
                tables["schedules"]![index] = schedule
                tables[historyKey, default: []].insert(["id": id, "schedule_id": scheduleID, "user_id": DemoFixture.userID,
                                                        "saved_at": now, "changes": changes], at: 0)
                return withAttendance(schedule, group: group)
            }
            if parts.count == 4 {
                if r.method == "PATCH" {
                    guard let i = tables["schedules"]?.firstIndex(where: { $0["id"] as? String == parts[3] && $0["group_id"] as? String == group }) else { throw fail("Schedule not found") }
                    if body["is_active"] as? Bool == true {
                        deactivateSchedules(in: group, except: parts[3])
                    } else if body["is_active"] as? Bool == false && tables["schedules"]![i]["is_active"] as? Bool == true {
                        let revision = tables["schedules"]![i]["revision"] as? Int ?? 0
                        tables["schedules"]![i]["revision"] = revision + 1
                    }
                    tables["schedules"]![i].merge(body) { _, new in new }
                }
                let schedule = try one("schedules", "id", parts[3])
                return r.method == "GET" ? withAttendance(schedule, group: group) : schedule
            }
            if r.method == "POST" {
                var row = body; row["id"] = id; row["group_id"] = group; row["created_by"] = DemoFixture.userID; row["created_at"] = now; row["is_active"] = false; row["items"] = []
                tables["schedules", default: []].append(row); return row
            }
            return rows("schedules", "group_id", group)
        case "personal-schedule":
            let historyKey = "history-" + group
            if parts.last == "history" { return tables[historyKey, default: []] }
            let active = rows("schedules", "group_id", group).first { $0["is_active"] as? Bool == true }
            guard let scheduleID = active?["id"] as? String else {
                if r.method == "PATCH" { throw fail("Create or apply an active group plan first.") }
                return [[String: Any]]()
            }
            let key = "personal-" + scheduleID
            let inherited = inheritedAgenda(active?["items"] as? [[String: Any]] ?? [], for: DemoFixture.userID)
            let previous = tables[key] ?? inherited
            guard r.method == "PATCH" else { return previous }
            let proposed = body["items"] as? [[String: Any]] ?? []
            guard (body["schedule_id"] as? String ?? scheduleID) == scheduleID,
                  proposed.allSatisfy({ $0["schedule_id"] as? String == scheduleID }) else {
                throw fail("The active schedule changed. Reopen your plan and try again.")
            }
            let sorted = proposed.sorted { FestivalClock.before($0["start_time"] as? String ?? "", $1["start_time"] as? String ?? "") }
            let festivalID = try one("groups", "id", group)["festival_id"] as! String
            let copies = body["copied_item_ids"] as? [String: String] ?? [:]
            var lastEnd: Date?
            for item in sorted {
                let old = previous.first {
                    let id = $0["id"] as? String ?? ""
                    return (copies[id] ?? id) == item["id"] as? String
                }
                try validateAgendaItem(item, previous: old, festivalID: festivalID, groupID: group)
                guard let start = FestivalClock.date(item["start_time"] as? String ?? ""),
                      let end = FestivalClock.date(item["end_time"] as? String ?? ""), start < end else {
                    throw fail("Every event must end after it starts.")
                }
                if let lastEnd, start < lastEnd { throw fail("Events overlap in your plan.") }
                lastEnd = end
            }
            let changes = revisionChanges(from: previous, to: sorted, copies: body["copied_item_ids"] as? [String: String] ?? [:])
            if !changes.isEmpty {
                tables[historyKey, default: []].insert(["id": id, "schedule_id": scheduleID, "user_id": DemoFixture.userID,
                                                        "saved_at": now, "changes": changes], at: 0)
            }
            tables[key] = sorted
            return sorted
        case "schedule-options":
            if parts.last == "apply", parts.count == 5 {
                let option = try one("options", "id", parts[3])
                let details = try JSONSerialization.jsonObject(with: Data((option["details_json"] as! String).utf8)) as! [String: Any]
                let scheduleID = option["schedule_id"] as? String ?? id
                let items = (details["items"] as? [[String: Any]] ?? []).map { item in
                    var item = item
                    item["schedule_id"] = scheduleID
                    return item
                }
                let oldRevision = tables["schedules"]?.first { $0["id"] as? String == scheduleID }?["revision"] as? Int
                let schedule: [String: Any] = ["revision": (oldRevision ?? 0) + 1, "id": scheduleID, "group_id": group, "name": option["option_type"]!, "created_by": DemoFixture.userID, "created_at": now, "is_active": true, "items": items]
                deactivateSchedules(in: group, except: scheduleID)
                if let index = tables["schedules"]?.firstIndex(where: { $0["id"] as? String == scheduleID }) {
                    tables["schedules"]![index] = schedule
                } else {
                    tables["schedules", default: []].append(schedule)
                }
                if let index = tables["options"]?.firstIndex(where: { $0["id"] as? String == parts[3] }) {
                    tables["options"]![index]["schedule_id"] = scheduleID
                }
                return schedule
            }
            if parts.last == "generate" {
                let options = try DemoFixture.options(group: group)
                tables["options"] = options; return ["options": options]
            }
            return rows("options", "group_id", group)
        case "constraints":
            if r.method == "DELETE", parts.count == 4 { tables["constraints"]?.removeAll { $0["id"] as? String == parts[3] }; return NSNull() }
            if r.method == "POST" { var row = body; row["id"] = id; row["group_id"] = group; tables["constraints", default: []].append(row); return row }
            return rows("constraints", "group_id", group)
        case "ai":
            if parts.last == "parse-request" {
                return ["constraints": [["user_id": DemoFixture.userID, "type": "break", "parameters_json": "{\"label\":\"Dinner\",\"duration_minutes\":30,\"start\":\"2026-11-14T18:00:00-05:00\",\"end\":\"2026-11-14T20:00:00-05:00\"}"]], "explanation": "Demo interpretation: 30-minute dinner between 6 and 8 pm. Review and correct these inputs before applying."]
            }
            if parts.last == "suggest-schedules" { let options = try DemoFixture.options(group: group); tables["options"] = options; return ["options": options] }
            return ["explanation": "The two full sets overlap. Keep your higher-priority set and choose the later Echo performance. Walking estimates are approximate; published performance times stay unchanged."]
        case "meetups":
            let festivalID = try one("groups", "id", group)["festival_id"] as! String
            if let pin = marker(body["marker"]), pin.mapId != maps[festivalID]?.last?.id
                || !(0...1).contains(pin.x) || !(0...1).contains(pin.y) {
                throw fail("Select a marker on the current festival map.")
            }
            if parts.last == "proposals", parts.count == 5 {
                let meetup = try one("meetups", "id", parts[3])
                guard meetup["group_id"] as? String == group, meetup["status"] as? String == "planned" else {
                    throw fail("Meetup unavailable")
                }
                let originalMarker = meetup["marker"] ?? NSNull()
                let proposedMarker = body["marker"] ?? originalMarker
                guard !tables["proposals", default: []].contains(where: { $0["meetup_id"] as? String == parts[3] && $0["status"] as? String == "pending" && $0["is_current"] as? Bool == true }) else { throw fail("A proposal is already pending") }
                let location = body["location"] as? String ?? meetup["location"] as! String
                let time = body["meetup_time"] as? String ?? meetup["meetup_time"] as! String
                guard location != meetup["location"] as? String || time != meetup["meetup_time"] as? String || marker(originalMarker) != marker(proposedMarker) else { throw fail("Propose a different time or place") }
                let votes: [[String: Any]] = rows("members", "group_id", group).map { member in
                    let user = member["user_id"] as! String
                    return ["user_id": user, "user_name": DemoFixture.people[user] ?? "Member", "response": user == DemoFixture.userID ? "accepted" : "pending", "note": NSNull(), "responded_at": user == DemoFixture.userID ? now as Any : NSNull()]
                }
                var proposal: [String: Any] = ["id": id, "group_id": group, "meetup_id": parts[3], "proposed_by": DemoFixture.userID, "proposed_by_name": "Alex", "original_location": meetup["location"]!, "original_meetup_time": meetup["meetup_time"]!, "original_marker": originalMarker, "proposed_marker": proposedMarker, "proposed_location": location, "proposed_meetup_time": time, "is_current": true, "status": "pending", "created_at": now, "resolved_at": NSNull(), "votes": votes]
                for index in tables["proposals", default: []].indices {
                    if tables["proposals"]![index]["meetup_id"] as? String == parts[3],
                       tables["proposals"]![index]["status"] as? String == "pending" {
                        tables["proposals"]![index]["status"] = "superseded"
                        tables["proposals"]![index]["resolved_at"] = now
                    }
                }
                if votes.count == 1, let index = tables["meetups"]?.firstIndex(where: { $0["id"] as? String == parts[3] }) {
                    tables["meetups"]![index]["location"] = location
                    tables["meetups"]![index]["meetup_time"] = time
                    tables["meetups"]![index]["marker"] = proposedMarker
                    tables["meetups"]![index].removeValue(forKey: "my_response")
                    tables["meetups"]![index]["accepted_count"] = 0
                    tables["meetups"]![index]["member_responses"] = [String: String]()
                    proposal["status"] = "accepted"
                    proposal["resolved_at"] = now
                    proposal["is_current"] = false
                }
                tables["proposals", default: []].append(proposal)
                return proposal
            }
            if parts.count == 3 {
                if r.method == "POST" { var row = body; row["id"] = id; row["group_id"] = group; row["created_by"] = DemoFixture.userID; row["status"] = "planned"; row["member_responses"] = [String: String](); row["accepted_count"] = 0; tables["meetups", default: []].append(row); return row }
                let memberIDs = Set(rows("members", "group_id", group).compactMap { $0["user_id"] as? String })
                return rows("meetups", "group_id", group).map { meetup in
                    var meetup = meetup
                    let responses = (meetup["member_responses"] as? [String: String] ?? [:])
                        .filter { memberIDs.contains($0.key) }
                    meetup["member_responses"] = responses
                    meetup["my_response"] = responses[DemoFixture.userID]
                    meetup["accepted_count"] = responses.values.filter { $0 == "yes" }.count
                    return meetup
                }
            }
            guard let index = tables["meetups"]?.firstIndex(where: { $0["id"] as? String == parts[3] && $0["group_id"] as? String == group }) else { throw fail("Meetup not found") }
            if parts.last == "respond" {
                let response = body["response"] as? String ?? "yes"
                tables["meetups"]![index]["my_response"] = response
                var responses = tables["meetups"]![index]["member_responses"] as? [String: String] ?? [:]
                responses[DemoFixture.userID] = response
                tables["meetups"]![index]["member_responses"] = responses
                tables["meetups"]![index]["accepted_count"] = responses.values.filter { $0 == "yes" }.count
                return ["meetup_id": parts[3], "user_id": DemoFixture.userID, "response": response]
            }
            tables["meetups"]![index].merge(body) { _, new in new }; return tables["meetups"]![index]
        default: throw fail("Demo operation unavailable")
        }
    }
}

enum DemoFixture {
    static func id(_ n: Int) -> String { String(format: "00000000-0000-0000-0000-%012x", n) }
    static let userID = id(1), festivalID = id(10), groupID = id(50), scheduleID = id(60)
    static let mapID = id(500)
    static let sampleMap: FestivalMap = {
        let width = 800, height = 500
        let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                               bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                               bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        canvas.setFillColor(red: 0.88, green: 0.94, blue: 0.85, alpha: 1)
        canvas.fill(CGRect(x: 0, y: 0, width: width, height: height))
        canvas.setStrokeColor(red: 0.98, green: 0.96, blue: 0.84, alpha: 1)
        canvas.setLineWidth(34)
        canvas.move(to: CGPoint(x: 125, y: 90))
        canvas.addCurve(to: CGPoint(x: 660, y: 385), control1: CGPoint(x: 270, y: 310), control2: CGPoint(x: 460, y: 135))
        canvas.strokePath()
        let sites: [(CGFloat, CGFloat, String)] = [
            (120, 90, "Main Entrance"), (320, 225, "Fountain"), (560, 340, "Grove Stage"), (660, 415, "Main Stage")
        ]
        for (x, y, title) in sites {
            canvas.setFillColor(red: 0.24, green: 0.39, blue: 0.31, alpha: 1)
            canvas.fillEllipse(in: CGRect(x: x - 18, y: y - 18, width: 36, height: 36))
            canvas.textPosition = CGPoint(x: x - 55, y: y - 48)
            CTLineDraw(CTLineCreateWithAttributedString(NSAttributedString(
                string: title, attributes: [
                    NSAttributedString.Key(kCTFontAttributeName as String): CTFontCreateWithName("Helvetica-Bold" as CFString, 24, nil)
                ]
            )), canvas)
        }
        let data = NSMutableData()
        let destination = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(destination, canvas.makeImage()!, nil)
        precondition(CGImageDestinationFinalize(destination))
        return FestivalMap(id: mapID, festivalId: festivalID, contentType: "image/png", data: data as Data)
    }()
    static let artists = Dictionary(uniqueKeysWithValues: ["Nova", "Echo", "Lumen", "Vale", "Kestrel", "Harbor", "Mira Sol"].enumerated().map { (id(30 + $0.offset), $0.element) })
    static let stages = [id(20): "Main Stage", id(21): "Grove Stage", id(22): "Forest Stage"]
    static let people = [id(1): "Alex", id(2): "Sam", id(3): "Jordan", id(4): "Daniel"]
    /// Demo sign-up emails, matching the backend seed (name@example.com).
    static func email(_ userID: String) -> String? { people[userID].map { $0.lowercased() + "@example.com" } }
    static func timestamp(_ time: String, day: String = "14") -> String { "2026-11-\(day)T\(time):00-05:00" }
    static func planItems(schedule: String) -> [[String: Any]] {
        [item(70, schedule, performance: id(40), start: "17:00", end: "17:45"), item(71, schedule, performance: nil, start: "18:00", end: "18:30"), item(72, schedule, performance: id(47), start: "20:45", end: "21:30")]
    }
    static func item(_ n: Int, _ schedule: String, performance: String?, start: String, end: String) -> [String: Any] {
        ["id": id(n), "schedule_id": schedule, "performance_id": performance as Any? ?? NSNull(), "user_id": NSNull(), "item_type": performance == nil ? "break" : "performance", "start_time": timestamp(start), "end_time": timestamp(end)]
    }
    /// Each member's saved plan for the "Group split up" scenario. Together they show a set
    /// everyone dropped (Harbor), sets only some attend, and a four-way split around 19:00.
    static func splitPlans(schedule: String) -> [String: [[String: Any]]] {
        func own(_ n: Int, _ member: String, _ performance: String?, _ start: String, _ end: String, name: String? = nil) -> [String: Any] {
            var row = item(n, schedule, performance: performance, start: start, end: end)
            row["user_id"] = member
            if let name { row["break_name"] = name }
            return row
        }
        let alex = id(1), sam = id(2), jordan = id(3), daniel = id(4)
        return [
            alex: [own(220, alex, id(40), "17:00", "17:45"), own(221, alex, nil, "18:00", "18:30"),
                   own(222, alex, id(43), "18:45", "19:15"), own(223, alex, id(47), "20:45", "21:30")],
            sam: [own(230, sam, id(40), "17:00", "17:45"), own(231, sam, nil, "18:00", "18:30"),
                  own(232, sam, id(44), "19:00", "19:45"), own(233, sam, id(47), "20:45", "21:30")],
            jordan: [own(240, jordan, id(41), "17:00", "17:45"), own(241, jordan, nil, "18:00", "18:30"),
                     own(242, jordan, id(45), "19:00", "19:45")],
            daniel: [own(250, daniel, nil, "18:00", "18:30"), own(251, daniel, nil, "19:00", "19:40", name: "Tacos")],
        ]
    }
    static func options(group: String) throws -> [[String: Any]] {
        try [0,1].map { index in
            var items = planItems(schedule: scheduleID)
            items.append(item(73, scheduleID, performance: id(45), start: "19:00", end: "19:45"))
            if index == 0 { var echo = item(74, scheduleID, performance: id(41), start: "17:00", end: "17:45"); echo["user_id"] = id(3); items.append(echo) }
            let details: [String: Any] = ["items": items, "explanation": index == 0 ? "Alex and Sam see Nova. Jordan sees Echo, then rejoins for dinner. More favorites, with some time apart." : "Everyone stays together. Jordan misses Echo. More shared time, with one preference trade-off.", "together_minutes": index == 0 ? 75 : 120, "missed_must_sees": index == 0 ? [] : ["Echo · Jordan"]]
            return ["id": id(80+index), "group_id": group, "schedule_id": NSNull(), "option_type": index == 0 ? "More individual favorites" : "More time together", "score": index == 0 ? 0.95 : 0.88, "details_json": String(data: try JSONSerialization.data(withJSONObject: details), encoding: .utf8)!]
        }
    }
    static func tables() -> [String: [[String: Any]]] {
        let now = timestamp("15:20")
        let performanceInfo: [(Int, Int, String, String)] = [(30,20,"17:00","17:45"),(31,21,"17:00","17:45"),(32,22,"18:00","18:40"),(33,20,"18:45","19:15"),(31,21,"19:00","19:45"),(34,22,"19:00","19:45"),(35,21,"20:00","20:40"),(36,20,"20:45","21:30")]
        let performances: [[String: Any]] = performanceInfo.enumerated().map { index, p in ["id": id(40+index), "festival_id": festivalID, "artist_id": id(p.0), "stage_id": id(p.1), "start_time": timestamp(p.2), "end_time": timestamp(p.3), "artist_name": artists[id(p.0)]!, "stage_name": stages[id(p.1)]!] }
        return [
            "users": people.sorted { $0.key < $1.key }.map { ["id": $0.key, "name": $0.value, "email": $0.value.lowercased()+"@example.com", "created_at": now] },
            "festivals": [["id": festivalID, "created_by": userID, "name": "Electric Forest", "location": "Rothbury, MI · fictional sample lineup", "start_date": "2026-11-13", "end_date": "2026-11-14", "timezone": "America/Detroit"]],
            "performances": performances,
            "stages": stages.sorted { $0.key < $1.key }.map { ["id": $0.key, "festival_id": festivalID, "name": $0.value, "location": NSNull()] },
            "artists": artists.sorted { $0.key < $1.key }.map { ["id": $0.key, "name": $0.value, "spotify_id": NSNull()] },
            "groups": [["id": groupID, "name": "Forest Crew", "festival_id": festivalID, "creator_id": userID, "created_at": now]],
            "members": people.sorted { $0.key < $1.key }.map { ["group_id": groupID, "user_id": $0.key, "joined_at": now, "name": $0.value] },
            "preferences": [31,33,36].map { ["id": id(100+$0), "group_id": groupID, "user_id": userID, "artist_id": id($0), "priority": "must_see"] },
            "schedules": [["id": scheduleID, "group_id": groupID, "name": "Saturday together", "created_by": userID, "created_at": now, "is_active": true, "items": planItems(schedule: scheduleID)]],
            "meetups": [["id": id(90), "title": "Dinner Reunion", "accepted_count": 1, "member_responses": [id(2): "yes", id(3): "maybe", id(4): "no"], "marker": ["map_id": mapID, "x": 0.40, "y": 0.55], "group_id": groupID, "location": "Fountain — east side", "meetup_time": timestamp("20:00"), "created_by": id(2), "status": "planned"]],
            "proposals": [["id": id(300), "group_id": groupID, "meetup_id": id(90), "proposed_by": id(2), "proposed_by_name": "Sam", "original_marker": ["map_id": mapID, "x": 0.40, "y": 0.55], "proposed_marker": ["map_id": mapID, "x": 0.15, "y": 0.82], "original_location": "Fountain — east side", "original_meetup_time": timestamp("20:00"), "proposed_location": "Main Entrance", "proposed_meetup_time": timestamp("20:30"), "is_current": true, "status": "pending", "created_at": now, "resolved_at": NSNull(), "votes": people.keys.sorted().map { user -> [String: Any] in ["user_id": user, "user_name": people[user]!, "response": user == id(2) ? "accepted" : "pending", "note": NSNull(), "responded_at": user == id(2) ? now as Any : NSNull()] }]],
            "invitations": [], "options": [], "constraints": []
        ]
    }
}

enum DemoScenario: String, CaseIterable, Identifiable, Sendable {
    case baseline = "Shared plan", noPlan = "No plan yet", noGroup = "No groups yet", walking = "Walking problem", overlap = "Overlapping sets", split = "Group split up"
    var id: String { rawValue }
}
