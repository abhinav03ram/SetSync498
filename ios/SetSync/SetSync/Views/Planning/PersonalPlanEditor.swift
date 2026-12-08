import SwiftUI

enum ScheduleEditingMode {
    case personal, group
}

struct PersonalPlanEditor: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var mode: ScheduleEditingMode = .personal
    var selectedItem: ScheduleItem? = nil
    var adding = false
    @State private var groupScheduleID: String?
    @State private var groupRevision = 0
    @State private var original: [ScheduleItem] = []
    @State private var draft: [ScheduleItem] = []
    @State private var loaded = false
    @State private var search = ""
    @State private var candidatePerformance: Performance?
    @State private var adjustingAttendance = false
    @State private var review = false
    @State private var reviewedDraft: [ScheduleItem] = []
    @State private var editing = false
    @State private var kind: ItemKind = .performance
    @State private var breakStart = Date()
    @State private var duration = "30"
    @State private var breakName = ""
    @State private var breakLocation = ""
    @State private var breakMarker: MapMarker?
    @AppStorage("walkingMinutes") private var walkingMinutes = 15

    private enum ItemKind: String, CaseIterable { case performance = "Performance", rest = "Break" }
    private var selectedChanged: Bool {
        guard let selectedItem else { return false }
        return !draft.contains { selectedItem.matchesPlanItem($0) }
    }
    private var available: [Performance] {
        store.performances.filter { performance in
            !draft.contains { $0.performanceId == performance.id } &&
            (search.isEmpty || store.artist(performance.artistId).localizedCaseInsensitiveContains(search)) &&
            canStage(type: "performance", start: performance.startTime, end: performance.endTime)
        }.sorted { FestivalClock.before($0.startTime, $1.startTime) }
    }
    private var breakTime: PlanBreakTime { PlanBreakTime(start: breakStart, minutes: Int(duration) ?? 0) }
    private var festivalDays: ClosedRange<Date> {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = FestivalClock.zone
        let lineupDays = store.days.compactMap(FestivalClock.localDay)
        let today = calendar.startOfDay(for: breakStart)
        let existingDay = selectedItem.flatMap { FestivalClock.date($0.startTime) }.map { calendar.startOfDay(for: $0) }
        let dates = [store.festival?.startDate.flatMap(FestivalClock.localDay),
                     store.festival?.endDate.flatMap(FestivalClock.localDay), existingDay].compactMap { $0 }
        let days = lineupDays + dates
        let first = days.min() ?? today
        let last = days.max() ?? today
        let end = calendar.dateInterval(of: .day, for: last)?.end.addingTimeInterval(-1) ?? last
        return first...end
    }

    private var editorTitle: String {
        if mode == .group { return adding ? "Add to group plan" : "Edit group event" }
        return adding ? "Add to my plan" : "Edit my plan"
    }

    var body: some View {
        SheetShell(title: editorTitle) {
            Screen {
                if let selectedItem {
                    Card {
                        Text(store.title(selectedItem)).font(.headline)
                        Text([store.subtitle(selectedItem).nonempty, FestivalClock.range(selectedItem.startTime, selectedItem.endTime)].compactMap { $0 }.joined(separator: " · "))
                            .font(.caption).foregroundStyle(.secondary)
                        if mode == .group && affectedIDs(for: selectedItem).count > 1 {
                            Text("This edit applies to all planned assignments for this event.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if adjustingAttendance, let performance = store.performance(selectedItem),
                       let planned = draft.first(where: { $0.id == selectedItem.id }) {
                        AttendanceWindowForm(performance: performance, planned: planned, buttonTitle: "Use this attendance",
                                             canStage: { start, end in
                            canStage(type: planned.itemType, start: start, end: end, performanceID: planned.performanceId)
                        }, timingWarnings: { start, end in
                            attendanceWarnings(planned.attending(from: start, until: end), replacing: true)
                        }) { start, end in
                            stageAttendance(planned.attending(from: start, until: end))
                            adjustingAttendance = false
                        }.id(planned.id)
                        Button("Cancel attendance change") { adjustingAttendance = false }
                    } else if selectedChanged {
                        Card {
                            if let replacement = draft.first(where: { $0.id == selectedItem.id }) {
                                Label(store.title(replacement), systemImage: "arrow.left.arrow.right")
                                Text(FestivalClock.range(replacement.startTime, replacement.endTime))
                            } else {
                                Label("Remove \(store.title(selectedItem))", systemImage: "minus.circle")
                            }
                            Button("Undo") { draft = original; editing = false }
                        }
                    } else {
                        if store.performance(selectedItem) != nil {
                            AttendanceAction(title: "Adjust attendance", symbol: "clock", tint: .blue) {
                                editing = false
                                candidatePerformance = nil
                                adjustingAttendance = true
                            }
                        }
                        AttendanceAction(title: selectedItem.itemType == "break" ? "Edit or replace break" : "Replace performance", symbol: "arrow.left.arrow.right.circle.fill", tint: .yellow) {
                            kind = selectedItem.itemType == "break" ? .rest : .performance
                            candidatePerformance = nil
                            editing = true
                        }
                        AttendanceAction(title: mode == .group ? "Remove from group plan" : "Remove from my plan", symbol: "minus.circle.fill", tint: .red) {
                            let affected = affectedIDs(for: selectedItem)
                            draft.removeAll { affected.contains($0.id) }
                            editing = false
                        }
                    }
                }
                if adding {
                    ForEach(draft.filter { !original.contains($0) }) { item in
                        Card {
                            Label("Add \(store.title(item))", systemImage: "plus.circle.fill")
                            Text(FestivalClock.range(item.startTime, item.endTime))
                            Button("Undo") { draft.removeAll { $0.id == item.id } }
                        }
                    }
                }
                if adding || editing {
                    Picker("Item type", selection: $kind) {
                        ForEach(ItemKind.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                    }.pickerStyle(.segmented)
                    if kind == .rest {
                        breakForm
                    } else if let performance = candidatePerformance {
                        Text(store.artist(performance.artistId)).font(.headline)
                        AttendanceWindowForm(performance: performance,
                                             buttonTitle: editing ? "Use this performance" : "Add performance",
                                             canStage: { canStage(type: "performance", start: $0, end: $1) },
                                             timingWarnings: { start, end in
                            let preview = store.item(for: performance).attending(from: start, until: end, id: performance.id)
                            return attendanceWarnings(preview, replacing: editing)
                        }) { start, end in
                            stage(store.item(for: performance).attending(from: start, until: end))
                            candidatePerformance = nil
                        }.id(performance.id)
                        Button("Choose another performance") { candidatePerformance = nil }
                    } else {
                        TextField("Search available sets", text: $search).textFieldStyle(.roundedBorder)
                        if available.isEmpty {
                            Text(editing ? "No matching performances overlap this event." : "No matching performances.")
                                .foregroundStyle(.secondary)
                        }
                        ForEach(available) { performance in
                            Button { candidatePerformance = performance } label: {
                                Card {
                                    ActionRow(title: store.artist(performance.artistId),
                                              subtitle: "\(FestivalClock.day(performance.startTime)) · \(FestivalClock.range(performance.startTime, performance.endTime))\n\(store.stage(performance.stageId))",
                                              symbol: editing ? "arrow.left.arrow.right" : "plus.circle")
                                }
                            }.buttonStyle(.plain).disabled(!store.writable)
                        }
                    }
                }
            }.safeAreaInset(edge: .bottom) {
                PrimaryButton(title: "Review change", enabled: store.writable && loaded && draft != original) {
                    reviewedDraft = mode == .group ? draft : accommodateBreaks(in: draft, comparedTo: original)
                    review = true
                }.padding(16).background(.regularMaterial)
            }
            .onAppear {
                guard !loaded else { return }
                if mode == .group {
                    groupScheduleID = store.activeSchedule?.id
                    groupRevision = store.activeSchedule?.revision ?? 0
                    original = store.groupItems.filter { $0.itemType == "performance" || $0.itemType == "break" }
                } else {
                    original = store.personalItems.filter { $0.itemType != "meetup" }
                }
                draft = original
                loadBreakFields(selectedItem)
                loaded = true
            }
            .navigationDestination(isPresented: $review) {
                PersonalPlanReviewView(original: original, proposed: reviewedDraft, walkingMinutes: walkingMinutes,
                                       onDone: { dismiss() }, groupScheduleID: groupScheduleID, groupRevision: groupRevision)
            }
        }
    }

    private func loadBreakFields(_ item: ScheduleItem?) {
        breakStart = item.flatMap { FestivalClock.date($0.startTime) }
            ?? store.performances.min(by: { FestivalClock.before($0.startTime, $1.startTime) }).flatMap { FestivalClock.date($0.startTime) }
            ?? store.festival?.startDate.flatMap(FestivalClock.localDay)
            ?? Date()
        let rest = item.flatMap { $0.itemType == "break" ? $0 : nil }
        breakName = rest?.breakName ?? ""
        breakLocation = rest?.breakLocation ?? ""
        breakMarker = rest?.marker
        duration = rest.flatMap { FestivalClock.date($0.endTime) }
            .map { String(max(1, Int($0.timeIntervalSince(breakStart) / 60))) } ?? "30"
    }

    private func affectedIDs(for item: ScheduleItem) -> Set<String> {
        guard mode == .group else { return [item.id] }
        return Set(original.filter { $0.sharesGroupEdit(with: item) }.map(\.id))
    }

    private func stageAttendance(_ item: ScheduleItem) {
        guard let selectedItem else { return }
        let affected = affectedIDs(for: selectedItem)
        draft = draft.map { affected.contains($0.id) ? $0.replacing(with: item) : $0 }
    }

    private func attendanceWarnings(_ item: ScheduleItem, replacing: Bool) -> [String] {
        let selected = replacing ? selectedItem : nil
        let changed = selected.map(affectedIDs(for:)) ?? [item.id]
        let proposed = selected == nil ? draft + [item] : draft.map {
            changed.contains($0.id) ? $0.replacing(with: item) : $0
        }
        let paths: [[ScheduleItem]]
        if mode == .group {
            paths = store.members.map { member in
                proposed.filter { entry in
                    entry.userId == nil || entry.userId == member.userId || (selected == nil && entry.id == item.id)
                }
            }
        } else {
            paths = [proposed.filter { $0.itemType != "meetup" }]
        }
        var seen = Set<String>()
        return paths.flatMap { path in
            AppStore.issues(items: path, performances: store.performances, walkMinutes: walkingMinutes)
        }.compactMap { issue in
            guard changed.contains(issue.first.id) || changed.contains(issue.second.id),
                  seen.insert(issue.id).inserted else { return nil }
            let events = "\(store.title(issue.first)) → \(store.title(issue.second))"
            return issue.overlap ? "Overlapping events · " + events
                : "Allow \(issue.walkMinutes) min to walk · " + events
        }
    }

    private var breakForm: some View {
        Card {
            TextField("Break name (optional)", text: $breakName).textFieldStyle(.roundedBorder)
            TextField("Location (optional)", text: $breakLocation).textFieldStyle(.roundedBorder)
            if let festivalID = store.festival?.id {
                BreakMapEditor(festivalID: festivalID, marker: $breakMarker)
            }
            let validDetails = (breakName.nonempty?.unicodeScalars.count ?? 0) <= 120 &&
                               (breakLocation.nonempty?.unicodeScalars.count ?? 0) <= 240
            if !validDetails {
                Text("Use up to 120 characters for the name and 240 for the location.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            DatePicker("Festival day", selection: $breakStart, in: festivalDays, displayedComponents: .date)
            DatePicker("Start time", selection: $breakStart, displayedComponents: .hourAndMinute)
            TextField("Duration in minutes", text: $duration).keyboardType(.numberPad)
                .accessibilityLabel("Duration in minutes")
            if let end = breakTime.end {
                let startTime = FestivalClock.iso(breakStart)
                let endTime = FestivalClock.iso(end)
                let eligible = canStage(type: "break", start: startTime, end: endTime)
                Text("\(FestivalClock.day(FestivalClock.iso(breakStart))) · \(FestivalClock.range(FestivalClock.iso(breakStart), FestivalClock.iso(end)))")
                    .font(.caption)
                Button(editing ? "Use this break" : "Add break") {
                    guard let scheduleID = store.activeSchedule?.id else { return }
                    stage(ScheduleItem(id: UUID().uuidString, scheduleId: scheduleID, performanceId: nil,
                                       userId: store.user?.id, itemType: "break",
                                       startTime: startTime, endTime: endTime,
                                       breakName: breakName.nonempty, breakLocation: breakLocation.nonempty,
                                       marker: breakMarker))
                }.disabled(!store.writable || !eligible || !validDetails)
                if !eligible {
                    Text("Choose a break that overlaps the performance.").font(.caption).foregroundStyle(.secondary)
                }
            } else {
                Text("Enter a duration from 1 to 1,440 minutes.").font(.caption).foregroundStyle(.secondary)
            }
        }.environment(\.timeZone, FestivalClock.zone)
    }

    private func canStage(type: String, start: String, end: String, performanceID: String? = nil) -> Bool {
        guard editing || adjustingAttendance, let selectedItem else { return true }
        let originalByID = Dictionary(uniqueKeysWithValues: original.map { ($0.id, $0) })
        let affected = mode == .group ? original.filter { $0.sharesGroupEdit(with: selectedItem) } : [selectedItem]
        return affected.allSatisfy { item in
            let previous = originalByID[item.id] ?? item
            if adjustingAttendance && previous.itemType == type && previous.performanceId == performanceID {
                return true
            }
            return previous.canReplace(withType: type, start: start, end: end)
        }
    }

    private func stage(_ item: ScheduleItem) {
        guard canStage(type: item.itemType, start: item.startTime, end: item.endTime) else { return }
        if editing {
            stageAttendance(item)
            editing = false
        } else if mode == .group {
            var shared = ScheduleItem(id: item.id, scheduleId: item.scheduleId, performanceId: item.performanceId,
                                      userId: nil, itemType: item.itemType, startTime: item.startTime,
                                      endTime: item.endTime, breakName: item.breakName, breakLocation: item.breakLocation)
            shared.marker = item.marker
            draft.append(shared)
        } else {
            draft.append(item)
        }
    }
}
struct PersonalPlanReviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let original: [ScheduleItem]
    let proposed: [ScheduleItem]
    var walkingMinutes = 15
    var onDone: (() -> Void)? = nil
    var groupScheduleID: String? = nil
    var groupRevision = 0
    @State private var saved = false
    @State private var stale = false
    @State private var walkingWarning: String?
    private var isGroup: Bool { groupScheduleID != nil }
    private var review: PersonalPlanReview {
        PersonalPlanReview(original: original, proposed: proposed, performances: store.performances, walkingMinutes: walkingMinutes)
    }

    var body: some View {
        let review = review
        let issues = isGroup ? groupTimingIssues() : review.issues
        let needsOverride = isGroup ? walkingWarning != nil || issues.contains { !$0.overlap } : review.canSave(allowWalkingConflicts: true) && !review.canSave
        let canSave = isGroup ? !review.removed.isEmpty || !review.added.isEmpty : review.canSave(allowWalkingConflicts: true)
        Screen {
            Eyebrow("Changes")
            ForEach(review.removed) { before in
                changeRow(before: before, after: review.added.first { $0.id == before.id })
            }
            ForEach(review.added.filter { added in !review.removed.contains { $0.id == added.id } }) { after in
                changeRow(before: nil, after: after)
            }
            if !canSave && review.removed.isEmpty && review.added.isEmpty {
                Text("No schedule changes.").foregroundStyle(.secondary)
            }
            if !issues.isEmpty {
                Eyebrow("Timing")
                ForEach(issues) { issue in
                    StatusBanner(title: issue.overlap ? "Overlapping events" : "Not enough walking time",
                                 message: timingMessage(issue), symbol: "exclamationmark.triangle")
                }
            }
            if let walkingWarning {
                StatusBanner(title: "Walking time warning", message: walkingWarning, symbol: "exclamationmark.triangle")
            }
            ForEach(meetupWarnings) { meetup in
                StatusBanner(title: "Meetup during scheduled attendance",
                             message: "\(meetup.title ?? meetup.location) · \(FestivalClock.time(meetup.meetupTime))",
                             symbol: "person.2")
            }
            if stale {
                StatusBanner(title: "Group schedule changed", message: "Reload the group schedule and review your changes again.", symbol: "arrow.clockwise")
                Button("Reload group schedule") {
                    Task {
                        if await store.perform({ try await store.refresh() }) { finish() }
                    }
                }.disabled(!store.writable)
            } else if saved {
                Label(isGroup ? "Group plan updated" : "Your plan was updated", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(SetSyncStyle.accent)
                Button("Done") { finish() }
            } else {
                PrimaryButton(title: needsOverride ? "Save with walking warnings" : isGroup ? "Save group plan" : "Save to my plan",
                              enabled: store.writable && canSave) {
                    save(allowWalkingConflicts: needsOverride)
                }
                if !isGroup && review.blockingIssues.contains(where: \.overlap) {
                    Text("Resolve overlapping events before saving.").font(.caption).foregroundStyle(.secondary)
                }
            }
        }.navigationTitle("Review changes").navigationBarTitleDisplayMode(.inline)
    }

    @ViewBuilder private func changeRow(before: ScheduleItem?, after: ScheduleItem?) -> some View {
        Card {
            if let before, let after {
                let replaced = before.itemType != after.itemType || before.performanceId != after.performanceId
                Label(replaced ? "Replace \(store.title(before)) with \(store.title(after))" : "Edit \(store.title(after))",
                      systemImage: replaced ? "arrow.left.arrow.right" : "pencil")
                Text("Before · " + detail(before)).font(.caption).foregroundStyle(.secondary)
                Text("After · " + detail(after)).font(.caption).foregroundStyle(.secondary)
                if before.marker != after.marker {
                    let description = after.marker == nil ? "Map marker removed" : before.marker == nil ? "Map marker added" : "Map marker moved"
                    Label(description, systemImage: "mappin").font(.caption)
                }
            } else if let item = before ?? after {
                Label(before == nil ? "Add \(store.title(item))" : "Remove \(store.title(item))",
                      systemImage: before == nil ? "plus.circle" : "minus.circle")
                Text(detail(item)).font(.caption).foregroundStyle(.secondary)
                if item.marker != nil { Label("Map marker", systemImage: "mappin").font(.caption) }
            }
        }
    }

    private var meetupWarnings: [Meetup] {
        store.meetups.filter { meetup in
            let going = store.meetupReplies[meetup.id] == "yes"
            guard meetup.status == "planned", meetup.groupId == store.selectedGroupID,
                  going || (isGroup && (meetup.acceptedCount ?? 0) > 0),
                  let time = FestivalClock.date(meetup.meetupTime) else { return false }
            return proposed.contains {
                guard $0.itemType == "performance",
                      (!isGroup || $0.userId == nil || (going && $0.userId == store.user?.id)),
                      let start = FestivalClock.date($0.startTime), let end = FestivalClock.date($0.endTime)
                else { return false }
                return start <= time && time < end
            }
        }
    }

    private func groupTimingIssues() -> [TimingIssue] {
        var seen = Set<String>()
        return store.members.flatMap { member in
            let before = original.filter { $0.userId == nil || $0.userId == member.userId }
            let after = proposed.filter { $0.userId == nil || $0.userId == member.userId }
            let previous = AppStore.issues(items: before, performances: store.performances, walkMinutes: walkingMinutes)
            return AppStore.issues(items: after, performances: store.performances, walkMinutes: walkingMinutes).filter { issue in
                !previous.contains { $0.id == issue.id && $0.overlap == issue.overlap && $0.availableMinutes <= issue.availableMinutes }
            }
        }.filter { seen.insert($0.id).inserted }
    }

    private func timingMessage(_ issue: TimingIssue) -> String {
        let events = "\(store.title(issue.first)) → \(store.title(issue.second))"
        guard !issue.overlap else { return events }
        return "\(events) · \(max(0, issue.availableMinutes)) min available, \(issue.walkMinutes) min walking allowance"
    }

    private func save(allowWalkingConflicts: Bool) {
        Task {
            if await store.perform({
                if let groupScheduleID {
                    do {
                        try await store.saveGroup(proposed, scheduleID: groupScheduleID, expectedRevision: groupRevision,
                                                  allowWalkingConflicts: allowWalkingConflicts, walkingMinutes: walkingMinutes)
                    } catch let error as APIError where error.code == "409" {
                        stale = true
                        return
                    } catch let error as APIError where error.code == "422" && error.message.hasPrefix("Walking time warning:") {
                        walkingWarning = String(error.message.dropFirst("Walking time warning: ".count))
                        return
                    }
                } else {
                    try await store.savePersonal(proposed, scheduleID: original.first?.scheduleId ?? proposed.first?.scheduleId)
                }
            }), !stale, walkingWarning == nil || allowWalkingConflicts { saved = true }
        }
    }

    private func finish() {
        if let onDone { onDone() } else { dismiss() }
    }

    private func detail(_ item: ScheduleItem) -> String {
        let times = "\(FestivalClock.day(item.startTime)) · \(FestivalClock.range(item.startTime, item.endTime))"
        return [store.subtitle(item).nonempty, times].compactMap { $0 }.joined(separator: " · ")
    }
}
struct TimingFixView: View {
    @Environment(AppStore.self) private var store
    let walkMinutes: Int
    @State private var analysis: ConflictExplanationResponse?
    @State private var analysedItems: [ScheduleItem]?
    @State private var reviewItems: [ScheduleItem]?
    private var issue: TimingIssue? { AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: walkMinutes).first }
    /// The server's analysis of this issue, only while it describes the plan currently on screen.
    private var detail: ConflictDetail? {
        guard let issue, analysedItems == store.personalItems else { return nil }
        return ConflictAnalysis.match(issue, in: analysis?.conflicts ?? [])
    }
    var body: some View {
        SheetShell(title: issue?.overlap == true ? "Resolve overlap" : "Fix walking time") {
            Screen {
                if let issue {
                    Card {
                        Text(store.title(issue.first) + " → " + store.title(issue.second)).font(.title3.bold())
                        Text("\(FestivalClock.range(issue.first.startTime, issue.first.endTime))\n\(FestivalClock.range(issue.second.startTime, issue.second.endTime))").font(.subheadline).foregroundStyle(.secondary)
                        Text(issue.overlap ? "You can’t attend both whole sets." : "\(issue.availableMinutes) minutes between sets; allow \(issue.walkMinutes) minutes to walk.")
                    }
                    if let detail {
                        Card {
                            Eyebrow("Why this is a conflict")
                            Text(detail.message)
                            if let available = detail.availableMinutes, let required = detail.requiredWalkMinutes, let short = detail.shortfallMinutes {
                                Text("\(Int(available.rounded())) min available · \(Int(required.rounded())) min walk · \(Int(short.rounded())) min short")
                                    .font(.caption.weight(.medium)).foregroundStyle(.secondary)
                            }
                        }.accessibilityIdentifier("timingFix.explanation")
                    } else if let analysis, analysedItems == store.personalItems {
                        Card { Eyebrow("Explanation"); Text(analysis.explanation) }
                    }
                    Button(analysis == nil ? "Explain this conflict" : "Check again") { Task { await explain() } }.disabled(!store.writable)
                    if let detail {
                        Eyebrow("Recommended fixes · checked against your whole plan")
                        ForEach(detail.recommendations) { recommendation in
                            Button { reviewItems = ConflictAnalysis.items(recommendation, original: store.personalItems, user: store.user?.id, scheduleID: store.personalItems.first?.scheduleId ?? store.activeSchedule?.id ?? "") } label: {
                                Card {
                                    ActionRow(title: recommendation.message,
                                              subtitle: recommendation.isAttendanceAdjustment ? "Changes when you arrive or leave · keeps both sets" : "Changes which performance you see",
                                              symbol: recommendation.isAttendanceAdjustment ? "clock.arrow.circlepath" : "arrow.left.arrow.right")
                                    if !recommendation.resolvesAllConflicts {
                                        Text("Other conflicts in your plan stay as they are.").font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                            }.buttonStyle(.plain)
                        }
                        if detail.recommendations.isEmpty {
                            Card { Label(detail.noAlternativeReason ?? "No suitable alternative is available.", systemImage: "exclamationmark.circle") }
                                .accessibilityIdentifier("timingFix.noAlternative")
                        }
                    } else {
                        // Offline, or before the server has checked the plan: local suggestions to review.
                        Eyebrow("Suggestions · review before saving")
                        ForEach(WalkingReplacement.options(for: issue, items: store.personalItems,
                                                           performances: store.performances, walkingMinutes: walkMinutes)) { option in
                            Button { reviewItems = option.proposed } label: {
                                Card {
                                    ActionRow(title: "Replace \(store.title(option.original)) with \(store.artist(option.performance.artistId))",
                                              subtitle: "\(store.stage(option.performance.stageId)) · \(FestivalClock.range(option.performance.startTime, option.performance.endTime))",
                                              symbol: "arrow.left.arrow.right")
                                }
                            }.buttonStyle(.plain)
                        }
                        if issue.overlap, let artistID = store.performance(issue.second)?.artistId {
                            let alternatives = store.performances.filter { $0.artistId == artistID && $0.id != issue.second.performanceId }
                            ForEach(alternatives) { p in
                                let replacement = store.personalItems.filter { $0.id != issue.second.id } + [store.item(for: p)]
                                if PersonalPlanReview(original: store.personalItems, proposed: replacement,
                                                      performances: store.performances, walkingMinutes: walkMinutes).canSave {
                                    Button { reviewItems = replacement } label: { Card { ActionRow(title: "Keep \(store.title(issue.first)); see \(store.artist(p.artistId)) later", subtitle: "\(FestivalClock.range(p.startTime, p.endTime)) · \(store.stage(p.stageId))", symbol: "star") } }.buttonStyle(.plain)
                                }
                            }
                        }
                    }
                    Button { reviewItems = store.personalItems.filter { $0.id != issue.second.id } } label: { Card { ActionRow(title: "Keep \(store.title(issue.first)); skip \(store.title(issue.second))", subtitle: "Published set times stay unchanged") } }.buttonStyle(.plain)
                    Button { reviewItems = store.personalItems.filter { $0.id != issue.first.id } } label: { Card { ActionRow(title: "Keep \(store.title(issue.second)); skip \(store.title(issue.first))", subtitle: "Changes only your attendance") } }.buttonStyle(.plain)
                    Text("Walking times are estimates. Review every change before saving.").font(.caption).foregroundStyle(.secondary)
                } else { EmptyState(symbol: "checkmark.circle", title: "Your timing looks good", message: "No overlaps or short walking gaps were found.") }
            }.navigationDestination(isPresented: Binding(get: { reviewItems != nil }, set: { if !$0 { reviewItems = nil } })) {
                if let reviewItems { PersonalPlanReviewView(original: store.personalItems, proposed: reviewItems, walkingMinutes: walkMinutes) }
            }
            .task(id: store.personalItems) { if store.writable && issue != nil { await explain() } }
        }
    }

    private func explain() async {
        guard let issue else { return }
        let items = store.personalItems
        await store.perform {
            let request = ConflictRequest(performanceIds: [issue.first.performanceId, issue.second.performanceId].compactMap { $0 },
                                          items: items.map(ConflictItemDraft.init), walkingMinutes: walkMinutes)
            let result: ConflictExplanationResponse = try await store.repository.execute(try .write(store.groupPath + "/ai/explain-conflict", request))
            analysis = result; analysedItems = items
        }
    }
}

/// Connects the server's conflict analysis to the plan on screen.
enum ConflictAnalysis {
    static func match(_ issue: TimingIssue, in conflicts: [ConflictDetail]) -> ConflictDetail? {
        let ids = Set([issue.first.performanceId, issue.second.performanceId].compactMap { $0 })
        return conflicts.first { Set($0.performanceIds) == ids } ?? conflicts.first { !Set($0.performanceIds).isDisjoint(with: ids) }
    }

    /// The proposed plan as editable items. Existing items keep their identity (and inheritance,
    /// which savePersonal turns into personal copies); newly added performances get new IDs.
    static func items(_ recommendation: ConflictRecommendation, original: [ScheduleItem], user: String?, scheduleID: String) -> [ScheduleItem] {
        let existing = Dictionary(uniqueKeysWithValues: original.map { ($0.id, $0) })
        return recommendation.proposedItems.map { proposed in
            if let id = proposed.id, let old = existing[id] {
                return ScheduleItem(id: old.id, scheduleId: old.scheduleId, performanceId: proposed.performanceId, userId: old.userId,
                                    itemType: proposed.itemType, startTime: proposed.startTime, endTime: proposed.endTime,
                                    breakName: old.breakName, breakLocation: old.breakLocation, marker: old.marker, isInherited: old.isInherited)
            }
            return ScheduleItem(id: UUID().uuidString, scheduleId: scheduleID, performanceId: proposed.performanceId, userId: user,
                                itemType: proposed.itemType, startTime: proposed.startTime, endTime: proposed.endTime,
                                breakName: proposed.breakName, breakLocation: proposed.breakLocation)
        }
    }
}
