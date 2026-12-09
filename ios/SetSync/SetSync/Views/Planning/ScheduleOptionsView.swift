import SwiftUI
struct ScheduleOptionsView: View {
    var onApplied: () -> Void = {}
    var body: some View {
        SheetShell(title: "Schedule options") { ScheduleOptionsContent(onApplied: onApplied) }
    }
}

/// Shared by ordinary generation and the direct natural-language review flow.
struct ScheduleOptionsContent: View {
    var onApplied: () -> Void = {}
    @Environment(AppStore.self) private var store
    @State private var pager = OptionPager()
    private var revisionStale: Bool {
        guard store.optionsGeneratedForGroupID == store.selectedGroupID,
              store.optionsGeneratedForScheduleID == store.activeSchedule?.id,
              let generatedRevision = store.optionsGeneratedForRevision,
              let currentRevision = store.activeSchedule?.revision
        else { return false }
        return generatedRevision != currentRevision
    }

    private var preferencesStale: Bool {
        guard store.optionsGeneratedForGroupID == store.selectedGroupID,
              store.optionsGeneratedForScheduleID == store.activeSchedule?.id,
              let generatedFingerprint = store.optionsGeneratedForMyPreferencesFingerprint
        else { return false }
        return generatedFingerprint != store.myPreferencesFingerprint
    }

    private var optionsStale: Bool { revisionStale || preferencesStale }

    private var staleMessage: String {
        if preferencesStale {
            return "Your preferences changed since these options were generated. Regenerate to update recommendations for you."
        }
        return "Your plan changed since these options were generated. Regenerate to compare against the latest version."
    }

    var body: some View {
        Screen {
            if optionsStale {
                StatusBanner(title: "Options out of date",
                             message: staleMessage,
                             symbol: "arrow.clockwise")
                PrimaryButton(title: "Regenerate options", symbol: "sparkles", enabled: store.writable) {
                    Task { await store.perform { try await store.generate() } }
                }
            }

            if store.options.isEmpty {
                EmptyState(symbol: "rectangle.stack", title: "No feasible options", message: "Try relaxing a constraint or adding more preferences.")
                PrimaryButton(title: "Generate options", symbol: "sparkles", enabled: store.writable) {
                    Task { await store.perform { try await store.generate() } }
                }
            } else if store.options.indices.contains(pager.index) {
                HStack {
                    Button { pager.previous() } label: { Image(systemName: "chevron.left").frame(width: 44, height: 44).background(.quaternary, in: Circle()) }
                        .disabled(pager.index == 0).accessibilityLabel("Previous schedule option")
                    Spacer()
                    VStack(spacing: 6) {
                        Text("Option \(pager.index + 1) of \(store.options.count)").font(.subheadline.bold())
                        if store.options.count <= 8 { HStack(spacing: 5) { ForEach(store.options.indices, id: \.self) { index in Circle().fill(index == pager.index ? SetSyncStyle.accent : Color.secondary.opacity(0.3)).frame(width: 5, height: 5) } }.accessibilityHidden(true) }
                    }.accessibilityIdentifier("scheduleOptions.position")
                    Spacer()
                    Button { pager.next(count: store.options.count) } label: { Image(systemName: "chevron.right").frame(width: 44, height: 44).background(SetSyncStyle.accent.opacity(0.12), in: Circle()) }
                        .disabled(pager.index == store.options.count - 1).accessibilityLabel("Next schedule option")
                }.buttonStyle(.plain)
                optionCard(store.options[pager.index])
            }
            NavigationLink { PlanningInputsView() } label: { Text("Adjust inputs").underline().font(.subheadline) }.frame(maxWidth: .infinity)
        }.navigationTitle("Schedule options").navigationBarTitleDisplayMode(.inline)
            .onChange(of: store.options.map(\.id)) { _, _ in pager.reset() }
    }
    private func optionCard(_ option: ScheduleOption) -> some View {
        let details = store.details(option)
        return Card {
            Text(option.optionType.replacingOccurrences(of: "_", with: " ").capitalized).font(.title3.bold())
            if let missed = details.missedMustSees { Label(missed.isEmpty ? "All Must Sees covered" : "Missed: " + missed.joined(separator: ", "), systemImage: missed.isEmpty ? "checkmark.circle.fill" : "exclamationmark.circle").font(.caption.weight(.medium)).foregroundStyle(missed.isEmpty ? Color.green : Color.orange) }
            if let minutes = details.togetherMinutes { Text("\(minutes) min together").font(.caption).foregroundStyle(.secondary) }
            Divider()
            ForEach(details.items.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { item in AgendaRow(item: item) }
            if details.items.isEmpty { Text(details.explanation ?? "Review this option’s details before applying.").font(.subheadline).foregroundStyle(.secondary) }
            ViewThatFits(in: .horizontal) {
                HStack { optionLinks(option) }
                VStack { optionLinks(option) }
            }
        }.accessibilityIdentifier("scheduleOptions.currentOption")
    }
    @ViewBuilder private func optionLinks(_ option: ScheduleOption) -> some View {
        NavigationLink { OptionExplanationView(option: option, onApplied: onApplied) } label: { Text("Why this plan?").font(.subheadline).frame(maxWidth: .infinity).padding(.vertical, 12) }.buttonStyle(.bordered)
        NavigationLink { OptionReviewView(option: option, onApplied: onApplied) } label: { Text("Review this plan").font(.subheadline.weight(.semibold)).frame(maxWidth: .infinity).padding(.vertical, 12) }.buttonStyle(.borderedProminent).tint(SetSyncStyle.accent)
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
            StatusBanner(title: "Group plan · preview", message: "Review this option before applying it to the group.", symbol: "person.3")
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
