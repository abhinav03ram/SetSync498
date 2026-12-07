import SwiftUI

struct PersonalPlanEditor: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var selectedItem: ScheduleItem? = nil
    var adding = false
    @State private var original: [ScheduleItem] = []
    @State private var draft: [ScheduleItem] = []
    @State private var loaded = false
    @State private var search = ""
    @State private var review = false
    @State private var reviewedDraft: [ScheduleItem] = []
    @State private var editing = false
    @State private var kind: ItemKind = .performance
    @State private var breakStart = Date()
    @State private var duration = "30"
    @State private var breakName = ""
    @State private var breakLocation = ""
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

    var body: some View {
        SheetShell(title: adding ? "Add to my plan" : "Edit my plan") {
            Screen {
                if let selectedItem {
                    Card {
                        Text(store.title(selectedItem)).font(.headline)
                        Text([store.subtitle(selectedItem).nonempty, FestivalClock.range(selectedItem.startTime, selectedItem.endTime)].compactMap { $0 }.joined(separator: " · "))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    if selectedChanged {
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
                        AttendanceAction(title: selectedItem.itemType == "break" ? "Edit or replace break" : "Replace performance", symbol: "arrow.left.arrow.right.circle.fill", tint: .yellow) {
                            kind = selectedItem.itemType == "break" ? .rest : .performance
                            editing = true
                        }
                        AttendanceAction(title: "Remove from my plan", symbol: "minus.circle.fill", tint: .red) {
                            draft.removeAll { $0.id == selectedItem.id }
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
                    } else {
                        TextField("Search available sets", text: $search).textFieldStyle(.roundedBorder)
                        if available.isEmpty {
                            Text(editing ? "No matching performances overlap this event." : "No matching performances.")
                                .foregroundStyle(.secondary)
                        }
                        ForEach(available) { performance in
                            Button { stage(store.item(for: performance)) } label: {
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
                    reviewedDraft = accommodateBreaks(in: draft, comparedTo: original)
                    review = true
                }.padding(16).background(.regularMaterial)
            }
            .onAppear {
                guard !loaded else { return }
                original = store.personalItems
                draft = original
                breakStart = selectedItem.flatMap { FestivalClock.date($0.startTime) }
                    ?? store.performances.min(by: { FestivalClock.before($0.startTime, $1.startTime) }).flatMap { FestivalClock.date($0.startTime) }
                    ?? store.festival?.startDate.flatMap(FestivalClock.localDay)
                    ?? Date()
                if let selectedItem, selectedItem.itemType == "break" {
                    breakName = selectedItem.breakName ?? ""
                    breakLocation = selectedItem.breakLocation ?? ""
                    if let end = FestivalClock.date(selectedItem.endTime) {
                        duration = String(max(1, Int(end.timeIntervalSince(breakStart) / 60)))
                    }
                }
                loaded = true
            }
            .navigationDestination(isPresented: $review) {
                PersonalPlanReviewView(original: original, proposed: reviewedDraft, walkingMinutes: walkingMinutes, onDone: { dismiss() })
            }
        }
    }

    private var breakForm: some View {
        Card {
            TextField("Break name (optional)", text: $breakName).textFieldStyle(.roundedBorder)
            TextField("Location (optional)", text: $breakLocation).textFieldStyle(.roundedBorder)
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
                                       breakName: breakName.nonempty, breakLocation: breakLocation.nonempty))
                }.disabled(!store.writable || !eligible || !validDetails)
                if !eligible {
                    Text("Choose a break that overlaps the performance.").font(.caption).foregroundStyle(.secondary)
                }
            } else {
                Text("Enter a duration from 1 to 1,440 minutes.").font(.caption).foregroundStyle(.secondary)
            }
        }.environment(\.timeZone, FestivalClock.zone)
    }

    private func canStage(type: String, start: String, end: String) -> Bool {
        guard editing, let selectedItem else { return true }
        return selectedItem.canReplace(withType: type, start: start, end: end)
    }

    private func stage(_ item: ScheduleItem) {
        guard canStage(type: item.itemType, start: item.startTime, end: item.endTime) else { return }
        if editing {
            guard let selectedItem, let index = draft.firstIndex(where: { $0.id == selectedItem.id }) else { return }
            let replacement = selectedItem.replacing(with: item)
            draft[index] = selectedItem.matchesPlanItem(replacement) ? selectedItem : replacement
            editing = false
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
    @State private var saved = false
    var body: some View {
        let review = PersonalPlanReview(original: original, proposed: proposed, performances: store.performances, walkingMinutes: walkingMinutes)
        Screen {
            StatusBanner(title: saved ? "Saved to my plan" : "My plan only · preview", message: "The group plan and your friends’ attendance stay unchanged.", symbol: "person.crop.circle")
            Eyebrow("Changes")
            ForEach(review.removed) { item in
                let adjusted = review.added.contains { $0.id == item.id && $0.performanceId == item.performanceId && item.performanceId != nil }
                if !adjusted {
                    Card { Label("Remove \(store.title(item))", systemImage: "minus.circle"); Text(detail(item)).font(.caption).foregroundStyle(.secondary) }
                }
            }
            ForEach(review.added) { item in
                let note = store.performance(item).flatMap { item.attendanceNote(for: $0) }
                Card {
                    Label(note == nil ? "Add \(store.title(item))" : "Attend \(store.title(item))", systemImage: note == nil ? "plus.circle" : "clock")
                    Text(detail(item)).font(.caption).foregroundStyle(.secondary)
                    if let note { Text(note).font(.caption).foregroundStyle(.secondary) }
                }
            }
            if review.removed.isEmpty && review.added.isEmpty { Text("No schedule changes.").foregroundStyle(.secondary) }
            Eyebrow("Timing")
            if review.issues.isEmpty { StatusBanner(title: "No timing problems found", message: "Using a \(walkingMinutes)-minute walking allowance between different stages.", symbol: "checkmark.circle") }
            ForEach(review.issues) { issue in StatusBanner(title: issue.overlap ? "Overlapping events" : "Not enough walking time", message: "\(store.title(issue.first)) → \(store.title(issue.second)). \(max(0, issue.availableMinutes)) min available; \(issue.walkMinutes) min walking allowance.", symbol: "exclamationmark.triangle") }
            if !saved {
                let canSave = review.canSave(allowWalkingConflicts: true)
                let needsOverride = canSave && !review.canSave
                PrimaryButton(title: needsOverride ? "Save anyway" : "Save to my plan", enabled: store.writable && canSave) {
                    Task { if await store.perform({ try await store.savePersonal(proposed, scheduleID: original.first?.scheduleId ?? proposed.first?.scheduleId) }) { saved = true } }
                }
                if review.blockingIssues.contains(where: \.overlap) {
                    Text("Resolve overlapping events before saving.").font(.caption).foregroundStyle(.secondary)
                } else if needsOverride {
                    Text("You may arrive late to some sets. You can still save this personal plan.").font(.caption).foregroundStyle(.secondary)
                } else if !review.issues.isEmpty {
                    Text("Existing walking conflicts can be fixed separately.").font(.caption).foregroundStyle(.secondary)
                }
            } else { Label("Your plan was updated", systemImage: "checkmark.circle.fill").foregroundStyle(SetSyncStyle.accent); Button("Done") { if let onDone { onDone() } else { dismiss() } } }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
    }

    private func detail(_ item: ScheduleItem) -> String {
        [store.subtitle(item).nonempty, FestivalClock.range(item.startTime, item.endTime)]
            .compactMap { $0 }.joined(separator: " · ")
    }
}
struct TimingFixView: View {
    @Environment(AppStore.self) private var store
    let walkMinutes: Int
    @State private var explanation: String?
    @State private var reviewItems: [ScheduleItem]?
    private var issue: TimingIssue? { AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: walkMinutes).first }
    var body: some View {
        SheetShell(title: issue?.overlap == true ? "Resolve overlap" : "Fix walking time") {
            Screen {
                if let issue {
                    Card {
                        Text(store.title(issue.first) + " → " + store.title(issue.second)).font(.title3.bold())
                        Text("\(FestivalClock.range(issue.first.startTime, issue.first.endTime))\n\(FestivalClock.range(issue.second.startTime, issue.second.endTime))").font(.subheadline).foregroundStyle(.secondary)
                        Text(issue.overlap ? "You can’t attend both whole sets." : "\(issue.availableMinutes) minutes between sets; allow \(issue.walkMinutes) minutes to walk.")
                    }
                    if let explanation { Card { Eyebrow("AI explanation"); Text(explanation) } }
                    Button("Explain this conflict") {
                        Task { await store.perform { let result: ExplanationResponse = try await store.repository.execute(try .write(store.groupPath + "/ai/explain-conflict", ConflictRequest(performanceIds: [issue.first.performanceId, issue.second.performanceId].compactMap { $0 }))); explanation = result.explanation } }
                    }.disabled(!store.writable)
                    Eyebrow("Recommended fixes · only your plan")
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
                    Button { reviewItems = store.personalItems.filter { $0.id != issue.second.id } } label: { Card { ActionRow(title: "Keep \(store.title(issue.first)); skip \(store.title(issue.second))", subtitle: "Published set times stay unchanged") } }.buttonStyle(.plain)
                    Button { reviewItems = store.personalItems.filter { $0.id != issue.first.id } } label: { Card { ActionRow(title: "Keep \(store.title(issue.second)); skip \(store.title(issue.first))", subtitle: "Changes only your attendance") } }.buttonStyle(.plain)
                    Text("Walking times are estimates. Review every change before saving.").font(.caption).foregroundStyle(.secondary)
                } else { EmptyState(symbol: "checkmark.circle", title: "Your timing looks good", message: "No overlaps or short walking gaps were found.") }
            }.navigationDestination(isPresented: Binding(get: { reviewItems != nil }, set: { if !$0 { reviewItems = nil } })) {
                if let reviewItems { PersonalPlanReviewView(original: store.personalItems, proposed: reviewItems, walkingMinutes: walkMinutes) }
            }
        }
    }
}
