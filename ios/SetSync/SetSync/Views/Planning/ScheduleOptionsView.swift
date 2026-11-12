import SwiftUI
struct ScheduleOptionsView: View {
    var onApplied: () -> Void = {}
    @Environment(AppStore.self) private var store
    var body: some View {
        SheetShell(title: "Schedule options") {
            Screen {
                Text("Find the right balance").font(.title2.bold())
                Text("Compare everyone’s favorites with time together. Review an option before changing the group plan.").foregroundStyle(.secondary)
                if store.options.isEmpty { EmptyState(symbol: "rectangle.stack", title: "No feasible options", message: "Try relaxing a constraint or adding more preferences.") }
                ForEach(Array(store.options.enumerated()), id: \.element.id) { index, option in
                    let details = store.details(option)
                    Card {
                        Eyebrow("Option \(index + 1)")
                        Text(option.optionType.replacingOccurrences(of: "_", with: " ").capitalized).font(.title3.bold())
                        Text("Score \(option.score.formatted(.number.precision(.fractionLength(2))))").font(.caption).foregroundStyle(.secondary)
                        if let missed = details.missedMustSees { Label(missed.isEmpty ? "No Must Sees missed" : "Missed: " + missed.joined(separator: ", "), systemImage: missed.isEmpty ? "checkmark.circle" : "exclamationmark.circle").font(.subheadline) }
                        if let minutes = details.togetherMinutes { Label("\(minutes) min planned together", systemImage: "person.2").font(.subheadline) }
                        NavigationLink { OptionExplanationView(option: option, onApplied: onApplied) } label: { Label("Why this plan?", systemImage: "questionmark.circle") }
                        NavigationLink { OptionReviewView(option: option, onApplied: onApplied) } label: { Text("Review this plan").fontWeight(.semibold).frame(maxWidth: .infinity).padding(12).foregroundStyle(.white).background(SetSyncStyle.accent, in: RoundedRectangle(cornerRadius: 10)) }.buttonStyle(.plain)
                    }
                }
                NavigationLink { PlanningInputsView() } label: { Text("Adjust planning inputs") }
            }
        }
    }
}
struct OptionExplanationView: View {
    @Environment(AppStore.self) private var store
    let option: ScheduleOption
    var onApplied: () -> Void = {}
    var body: some View {
        Screen {
            Eyebrow("Trade-offs")
            Card { Text(store.details(option).explanation ?? "The API did not include an explanation for this option."); if let missed = store.details(option).missedMustSees, !missed.isEmpty { Text("Missed Must Sees: " + missed.joined(separator: ", ")).foregroundStyle(.secondary) } }
            DisclosureGroup("All option details") { Text(option.detailsJson).font(.caption.monospaced()).textSelection(.enabled) }
            NavigationLink("Review this plan") { OptionReviewView(option: option, onApplied: onApplied) }
        }.navigationTitle("Why this plan?").navigationBarTitleDisplayMode(.inline)
    }
}
struct OptionReviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let option: ScheduleOption
    var onApplied: () -> Void = {}
    @State private var confirm = false
    var body: some View {
        Screen {
            StatusBanner(title: "Group plan · preview", message: "This option has not been applied. It will replace the group’s active plan.", symbol: "person.3")
            Text(option.optionType.replacingOccurrences(of: "_", with: " ").capitalized).font(.title2.bold())
            Eyebrow("Proposed agenda")
            ForEach(store.details(option).items.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { item in Card { AgendaRow(item: item) } }
            if store.details(option).items.isEmpty { Card { Text("The API did not include a readable agenda. Review its full details before applying."); Text(option.detailsJson).font(.caption.monospaced()).textSelection(.enabled) } }
            Card { Eyebrow("Consequences"); Text(store.details(option).explanation ?? "Applies this option to the whole group."); Text("Affects \(store.members.count) group members.").font(.caption).foregroundStyle(.secondary) }
            PrimaryButton(title: "Apply to group", enabled: store.writable && store.isOrganizer) { confirm = true }
            if !store.isOrganizer { Text("Your organizer can apply a group plan.").font(.footnote).foregroundStyle(.secondary) }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
            .confirmationDialog("Apply this group plan?", isPresented: $confirm, titleVisibility: .visible) {
                Button("Apply to group") { Task { if await store.perform({ try await store.apply(option) }) { onApplied(); dismiss() } } }
            } message: { Text("Everyone in \(store.group?.name ?? "your group") will see this plan.") }
    }
}
