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
    @State private var objective: ScheduleObjective?
    @State private var refining = false
    var body: some View {
        Screen {
            if store.optionsAreStale {
                StatusBanner(title: "Options out of date",
                             message: store.preferencesChangedSinceGeneration
                                ? "Your preferences changed. Regenerate for your latest priorities."
                                : "Your planning inputs or group plan changed. Regenerate to use the latest information.",
                             symbol: "arrow.clockwise")
            } else if store.options.isEmpty {
                if store.optionDiagnostics.isEmpty {
                    EmptyState(symbol: "rectangle.stack", title: "No schedule options", message: "Generate options using the latest saved planning inputs.")
                } else {
                    diagnosticsCard(store.optionDiagnostics.contains { $0.code == "search_limit" } ? "Search limit reached" : "No feasible options")
                }
            } else if store.options.indices.contains(pager.index) {
                if store.options.count > 1 {
                    optionNavigation
                } else if store.optionDiagnostics.isEmpty {
                    Text("One schedule option available").font(.subheadline.weight(.medium))
                } else {
                    diagnosticsCard("One feasible option")
                }
                optionCard(store.options[pager.index])
            }
            ScheduleObjectivePicker(selection: $objective)
            generateButton(store.options.isEmpty && !store.optionsAreStale ? "Generate options" : "Regenerate options")
            Button { refining = true } label: { Label("Refine with another request", systemImage: "text.bubble") }
                .disabled(!store.writable)
            NavigationLink("Adjust planning inputs") { PlanningInputsView() }
            NavigationLink("Edit artist preferences") { LineupView() }
        }.navigationTitle("Schedule options").navigationBarTitleDisplayMode(.inline)
            .onAppear { objective = store.optionObjective }
            .sheet(isPresented: $refining) { DescribeRequestView() }
            .onChange(of: store.options.map(\.id)) { _, _ in pager.reset() }
    }

    private func generateButton(_ title: String) -> some View {
        PrimaryButton(title: title, symbol: "sparkles", enabled: store.writable) {
            Task { await store.perform { try await store.generate(objective: objective) } }
        }
    }

    private func diagnosticsCard(_ title: String) -> some View {
        Card {
            Label(title, systemImage: "exclamationmark.circle").font(.headline)
            ForEach(Array(store.optionDiagnostics.enumerated()), id: \.offset) { _, diagnostic in
                let member = diagnostic.userId.map(store.person)
                Text(member.map { "\($0) · \(diagnostic.message)" } ?? diagnostic.message)
                    .font(.subheadline).foregroundStyle(.secondary)
                if let suggestion = diagnostic.suggestion {
                    Label(suggestion, systemImage: "lightbulb").font(.caption).foregroundStyle(.secondary)
                }
            }
            if store.options.isEmpty {
                Text("Your applied plan is unchanged. Adjust your planning inputs, then generate again.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.accessibilityIdentifier("scheduleOptions.diagnostics")
    }

    private var optionNavigation: some View {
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
    }

    private func optionCard(_ option: ScheduleOption) -> some View {
        let details = store.details(option)
        return Card {
            Text(option.displayName(details: details)).font(.title3.bold())
            if let goal = details.goal { Text(goal).font(.subheadline).foregroundStyle(.secondary) }
            Text("\(option.score.formatted(.number.precision(.fractionLength(0...2)))) preference points")
                .font(.subheadline.weight(.medium))
            if let changes = details.metrics?.stageChanges {
                Label("\(changes) stage \(changes == 1 ? "change" : "changes")", systemImage: "figure.walk")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let covered = details.metrics?.mustSeesCovered, let total = details.metrics?.mustSeesTotal, total > 0 {
                Text("\(covered) of \(total) Must Sees covered").font(.caption).foregroundStyle(.secondary)
            }
            if let missed = details.missedMustSees { Label(missed.isEmpty ? "All Must Sees covered" : "Missed: " + missed.joined(separator: ", "), systemImage: missed.isEmpty ? "checkmark.circle.fill" : "exclamationmark.circle").font(.caption.weight(.medium)).foregroundStyle(missed.isEmpty ? Color.green : Color.orange) }
            if let minutes = details.togetherMinutes { Text("\(minutes) min together").font(.caption).foregroundStyle(.secondary) }
            if let change = store.changes(option) {
                let lines = change.lines
                Text(lines.isEmpty ? "\(change.baselineTitle): no changes for you" : "\(change.baselineTitle): \(lines.count) change\(lines.count == 1 ? "" : "s") for you")
                    .font(.caption.weight(.medium)).accessibilityIdentifier("scheduleOptions.changeCount")
            }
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
        let details = store.details(option)
        Screen {
            if let change = store.changes(option) {
                OptionChangesCard(change: change)
            } else if let explanation = details.explanation { Card { Text(explanation) } }
            ForEach(details.members.filter { !$0.tradeoffs.isEmpty }) { member in
                Card {
                    Text(store.person(member.userId)).font(.headline)
                    ForEach(Array(member.tradeoffs.enumerated()), id: \.offset) { _, tradeoff in
                        Text(tradeoff).font(.subheadline).foregroundStyle(.secondary)
                    }
                }
            }
            if let missed = details.missedMustSees, !missed.isEmpty {
                Card { Text("Missed Must Sees · " + missed.joined(separator: ", ")).foregroundStyle(.secondary) }
            }
            NavigationLink("Review this plan") { OptionReviewView(option: option, onApplied: onApplied) }
        }.navigationTitle("Why this plan?").navigationBarTitleDisplayMode(.inline)
    }
}
/// What an option changes for the signed-in member, and which confirmed inputs it satisfies.
struct OptionChangesCard: View {
    let change: OptionChanges
    var body: some View {
        Card {
            Eyebrow(change.baselineTitle)
            let lines = change.lines
            if lines.isEmpty && change.baseline != "none" { Text("No changes to your sets or breaks.").foregroundStyle(.secondary) }
            if change.baseline == "none" { Text("No plan has been applied yet.").font(.subheadline).foregroundStyle(.secondary) }
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                Label(line.text, systemImage: line.symbol).font(.subheadline)
            }
            if let before = change.scoreBefore, let after = change.scoreAfter {
                Text("Your preference points: \(before.formatted(.number.precision(.fractionLength(0...2)))) → \(after.formatted(.number.precision(.fractionLength(0...2))))")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.accessibilityIdentifier("optionExplanation.changes")
        let requirements = change.requirements ?? []
        if requirements.contains(where: \.hard) {
            Card {
                Eyebrow("Requirements met")
                ForEach(requirements.filter(\.hard)) { requirement in
                    Label(requirement.text + (requirement.previewOnly ? " (this preview only)" : ""), systemImage: "checkmark.circle.fill")
                        .font(.subheadline).foregroundStyle(.primary)
                }
            }
        }
        if requirements.contains(where: { !$0.hard }) {
            Card {
                Eyebrow("Preferences")
                ForEach(requirements.filter { !$0.hard }) { Text($0.text).font(.subheadline).foregroundStyle(.secondary) }
            }
        }
    }
}
struct OptionReviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let option: ScheduleOption
    var onApplied: () -> Void = {}
    @State private var confirm = false
    var body: some View {
        let details = store.details(option)
        Screen {
            StatusBanner(title: "Group plan · preview", message: "Review this option before applying it to the group.", symbol: "person.3")
            Text(option.displayName(details: details)).font(.title2.bold())
            Eyebrow("Proposed agenda")
            ForEach(store.details(option).items.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { item in Card { AgendaRow(item: item) } }
            if store.details(option).items.isEmpty { Card { Text("The API did not include a readable agenda. Review its full details before applying."); Text(option.detailsJson).font(.caption.monospaced()).textSelection(.enabled) } }
            Card { Eyebrow("Consequences"); Text(store.details(option).explanation ?? "Applies this option to the whole group."); Text("Affects \(store.members.count) group members.").font(.caption).foregroundStyle(.secondary) }
            PrimaryButton(title: "Apply to group", enabled: store.writable && store.isOrganizer && !store.optionsAreStale) { confirm = true }
            if store.optionsAreStale { Text("Regenerate options before applying a plan.").font(.footnote).foregroundStyle(.secondary) }
            if !store.isOrganizer { Text("Your organizer can apply a group plan.").font(.footnote).foregroundStyle(.secondary) }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
            .confirmationDialog("Apply this group plan?", isPresented: $confirm, titleVisibility: .visible) {
                Button("Apply to group") { Task { if await store.perform({ try await store.apply(option) }) { onApplied(); dismiss() } } }
            } message: { Text("Everyone in \(store.group?.name ?? "your group") will see this plan.") }
    }
}
