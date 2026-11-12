import SwiftUI
struct PersonalPlanEditor: View {
    @Environment(AppStore.self) private var store
    var selectedItem: ScheduleItem? = nil
    var adding = false
    @State private var original: [ScheduleItem] = []
    @State private var draft: [ScheduleItem] = []
    @State private var loaded = false
    @State private var search = ""
    @State private var review = false
    @State private var replacing = false
    @AppStorage("walkingMinutes") private var walkingMinutes = 15
    private var changed: Bool { Set(draft.map(\.id)) != Set(original.map(\.id)) }
    private var selectedRemoved: Bool { selectedItem.map { selected in !draft.contains { $0.id == selected.id } } ?? false }
    private var additions: [ScheduleItem] { draft.filter { item in !original.contains { $0.id == item.id } } }
    private var available: [Performance] {
        store.performances.filter { p in
            !draft.contains { $0.performanceId == p.id } &&
            (search.isEmpty || store.artist(p.artistId).localizedCaseInsensitiveContains(search)) &&
            (!replacing || selectedItem.map { selected in
                guard let start = FestivalClock.date(p.startTime), let end = FestivalClock.date(p.endTime), let oldStart = FestivalClock.date(selected.startTime), let oldEnd = FestivalClock.date(selected.endTime) else { return false }
                return start < oldEnd && end > oldStart
            } == true)
        }.sorted { FestivalClock.before($0.startTime, $1.startTime) }
    }
    var body: some View {
        SheetShell(title: adding ? "Add to my plan" : "Edit my plan") {
            Screen {
                Label("Only my plan", systemImage: "person.crop.circle").font(.subheadline.weight(.semibold))
                if let selectedItem {
                    Eyebrow("Selected event")
                    Card { Text(store.title(selectedItem)).font(.headline); Text("\(store.subtitle(selectedItem)) · \(FestivalClock.range(selectedItem.startTime, selectedItem.endTime))").font(.caption).foregroundStyle(.secondary) }
                    if !selectedRemoved {
                        Eyebrow("Change")
                        if selectedItem.itemType == "performance" {
                            AttendanceAction(title: "Replace with a set at the same time", symbol: "arrow.left.arrow.right.circle.fill", tint: .yellow) { replacing = true }
                        }
                        AttendanceAction(title: selectedItem.itemType == "performance" ? "Remove me from this set" : "Remove from my plan", symbol: "minus.circle.fill", tint: .red) { draft.removeAll { $0.id == selectedItem.id }; replacing = false }
                    } else {
                        Card {
                            Label("Not attending \(store.title(selectedItem))", systemImage: "minus.circle.fill").foregroundStyle(.red)
                            Button("Undo") { draft = original; replacing = false }
                        }
                    }
                }
                if !additions.isEmpty {
                    Card { ForEach(additions) { item in HStack { Label("Add \(store.title(item))", systemImage: "plus.circle.fill"); Spacer(); Button("Undo") { draft.removeAll { $0.id == item.id }; if let selectedItem, !draft.contains(where: { $0.id == selectedItem.id }) { draft.append(selectedItem) } } } } }
                }
                if adding || replacing {
                    Eyebrow(replacing ? "Choose a replacement" : "Add a performance")
                    TextField("Search available sets", text: $search).textFieldStyle(.roundedBorder)
                    if available.isEmpty { Text(replacing ? "No other sets at this time. You can remove this set, then use + to add one later." : "No matching performances.").font(.subheadline).foregroundStyle(.secondary) }
                    ForEach(available) { p in
                        Button {
                            if replacing, let selectedItem { draft.removeAll { $0.id == selectedItem.id } }
                            draft.append(store.item(for: p)); replacing = false
                        } label: {
                            Card { ActionRow(title: store.artist(p.artistId), subtitle: "\(FestivalClock.day(p.startTime)) · \(FestivalClock.range(p.startTime, p.endTime))\n\(store.stage(p.stageId))", symbol: replacing ? "arrow.left.arrow.right" : "plus.circle") }
                        }.buttonStyle(.plain).disabled(!store.writable)
                    }
                }
            }.safeAreaInset(edge: .bottom) {
                VStack(spacing: 6) {
                    PrimaryButton(title: "Review change", enabled: store.writable && loaded && changed) { review = true }
                    Text("Your friends’ plans stay unchanged.").font(.caption).foregroundStyle(.secondary)
                }.padding(16).background(.regularMaterial)
            }
            .onAppear { if !loaded { original = store.personalItems; draft = original; loaded = true } }
            .navigationDestination(isPresented: $review) { PersonalPlanReviewView(original: original, proposed: draft, walkingMinutes: walkingMinutes) }
        }
    }
}
struct PersonalPlanReviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let original: [ScheduleItem]
    let proposed: [ScheduleItem]
    var walkingMinutes = 15
    @State private var saved = false
    private var removed: [ScheduleItem] { original.filter { old in !proposed.contains { $0.id == old.id } } }
    private var added: [ScheduleItem] { proposed.filter { new in !original.contains { $0.id == new.id } } }
    private var issues: [TimingIssue] { AppStore.issues(items: proposed, performances: store.performances, walkMinutes: walkingMinutes) }
    var body: some View {
        Screen {
            StatusBanner(title: saved ? "Saved to my plan" : "My plan only · preview", message: "The group plan and your friends’ attendance stay unchanged.", symbol: "person.crop.circle")
            Eyebrow("Changes")
            ForEach(removed) { item in Card { Label("Not attending \(store.title(item))", systemImage: "minus.circle"); Text(FestivalClock.range(item.startTime, item.endTime)).font(.caption).foregroundStyle(.secondary) } }
            ForEach(added) { item in Card { Label("Add \(store.title(item))", systemImage: "plus.circle"); Text("\(store.subtitle(item)) · \(FestivalClock.range(item.startTime, item.endTime))").font(.caption).foregroundStyle(.secondary) } }
            if removed.isEmpty && added.isEmpty { Text("No attendance changes.").foregroundStyle(.secondary) }
            Eyebrow("Timing")
            if issues.isEmpty { StatusBanner(title: "No timing problems found", message: "Using a \(walkingMinutes)-minute walking allowance between different stages.", symbol: "checkmark.circle") }
            ForEach(issues) { issue in StatusBanner(title: issue.overlap ? "Overlapping sets" : "Not enough walking time", message: "\(store.title(issue.first)) → \(store.title(issue.second)). \(max(0, issue.availableMinutes)) min available; \(issue.walkMinutes) min walking allowance.", symbol: "exclamationmark.triangle") }
            if !saved {
                PrimaryButton(title: "Save to my plan", enabled: store.writable && issues.isEmpty && (!removed.isEmpty || !added.isEmpty)) {
                    Task { if await store.perform({ try await store.savePersonal(proposed) }) { saved = true } }
                }
                if !issues.isEmpty { Text("Go back and resolve these timing problems before saving.").font(.caption).foregroundStyle(.secondary) }
            } else { Label("Your attendance was updated", systemImage: "checkmark.circle.fill").foregroundStyle(SetSyncStyle.accent); Button("Back") { dismiss() } }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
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
                    if issue.overlap, let artistID = store.performance(issue.second)?.artistId {
                        let alternatives = store.performances.filter { $0.artistId == artistID && $0.id != issue.second.performanceId }
                        ForEach(alternatives) { p in
                            let replacement = store.personalItems.filter { $0.id != issue.second.id } + [store.item(for: p)]
                            if AppStore.issues(items: replacement, performances: store.performances, walkMinutes: walkMinutes).isEmpty {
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
