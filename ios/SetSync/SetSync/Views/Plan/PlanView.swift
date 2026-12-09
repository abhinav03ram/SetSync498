import SwiftUI
struct PlanView: View {
    @Environment(AppStore.self) private var store
    @State private var describe = false
    @State private var options = false
    @State private var editEntry: PlanEditEntry?
    @State private var meetup = false
    @State private var selectedProposal: MeetupChangeProposal?
    @State private var manual = false
    @State private var planName = "My festival plan"
    @State private var fixing = false
    @State private var history: PlanScope?
    @AppStorage("walkingMinutes") private var walkingMinutes = 15
    private var issues: [TimingIssue] { AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: walkingMinutes) }
    private var editingMode: ScheduleEditingMode {
        store.scope == .group ? .group : .personal
    }

    private var canEditAgenda: Bool {
        store.scope == .group ? store.canEditGroupSchedule : store.activeSchedule != nil && !store.offline
    }

    private var agenda: [ScheduleAgendaDay] {
        ScheduleAgendaDay.build(items: store.visibleItems, meetups: store.meetups, groupID: store.selectedGroupID,
                                splits: store.scope == .group)
    }
    @State private var timelinePerformance: Performance?
    private var preferencesStaleForOptions: Bool {
        guard store.optionsGeneratedForGroupID == store.selectedGroupID else { return false }
        let generatedFingerprint = store.optionsGeneratedForMyPreferencesFingerprint ?? ""
        return generatedFingerprint != store.myPreferencesFingerprint
    }
    var body: some View {
        @Bindable var store = store
        Screen {
            FestivalHeader()
            if store.group == nil {
                EmptyState(symbol: "calendar.badge.plus", title: "Find your festival crew", message: "Create or join a group before building your plan.")
                PrimaryButton(title: "Go to groups") { store.tab = 2 }
            } else {
                if store.preferenceConfirmation != nil || preferencesStaleForOptions {
                    StatusBanner(title: "Recommendations out of date", message: "You changed your priorities. Regenerate schedule options to reflect your latest preferences.", symbol: "arrow.clockwise")
                    PrimaryButton(title: "Regenerate options", symbol: "sparkles", enabled: store.writable) { regenerateOptions() }
                }
                Picker("Plan scope", selection: $store.scope) { ForEach(PlanScope.allCases, id: \.self) { Text($0.rawValue).tag($0) } }.pickerStyle(.segmented)
                    ForEach(store.meetupProposals.filter { $0.status == "pending" }) { proposal in
                        Card {
                            Label("\(proposal.proposedByName) proposed a meetup change", systemImage: "envelope.badge").font(.headline)
                            Text("The current meetup stays in place until everyone accepts.").font(.subheadline).foregroundStyle(.secondary)
                            Button("Review proposal") { selectedProposal = proposal }
                        }
                    }
                NavigationLink { ReunionMapView() } label: { Label("Reunion Map", systemImage: "map") }
                if store.activeSchedule == nil {
                    Card {
                        EmptyState(symbol: "sparkles", title: "Your best day starts here", message: "Generate options from everyone’s preferences, or describe what you need first.")
                        PrimaryButton(title: "Generate options", symbol: "sparkles", enabled: store.writable) { compare() }
                        Button { describe = true } label: { Label("Describe a request", systemImage: "text.bubble") }.frame(maxWidth: .infinity).disabled(!store.writable)
                        Button("Build manually") { manual = true }.frame(maxWidth: .infinity).disabled(!store.writable || !store.isOrganizer)
                    }
                } else {
                    if store.scope == .mine && !issues.isEmpty {
                        Card {
                            Label("\(issues.count) timing \(issues.count == 1 ? "problem" : "problems")", systemImage: "exclamationmark.triangle").font(.headline)
                            Text(issues.first!.overlap ? "Events overlap in your plan." : "Allow more walking time between stages.").foregroundStyle(.secondary)
                            Button("Review fixes") { fixing = true }.disabled(store.offline)
                        }
                    }
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) { planActions }
                        VStack(alignment: .leading, spacing: 12) { planActions }
                    }.font(.caption.weight(.medium))
                    if store.scope == .group && store.activeSchedule?.items == nil {
                        StatusBanner(title: "Group agenda unavailable", message: "The schedule API returned plan metadata without its items. Your personal plan is available under Mine.", symbol: "calendar.badge.exclamationmark")
                    }
                    NavigationLink { PlanningInputsView() } label: { Label("Planning inputs", systemImage: "slider.horizontal.3") }
                    NavigationLink { GroupPlansView() } label: { Label("Manage group plans", systemImage: "rectangle.stack") }
                }
                HStack {
                    NavigationLink { MeetupListView() } label: { Label("Group meetups", systemImage: "mappin.and.ellipse") }
                    Spacer()
                    Button { meetup = true } label: { Image(systemName: "plus.circle") }
                        .accessibilityLabel("Create meetup").disabled(!store.writable)
                }
                if agenda.isEmpty { Card { Text("No agenda items yet").foregroundStyle(.secondary) } }
                ForEach(agenda) { day in
                    Eyebrow(day.title)
                    ForEach(day.items) { entry in
                        switch entry {
                        case .schedule(let item): scheduleRow(item)
                        case .split(let items):
                            Card { GroupTimelineView(items: items) { selectTimelineItem($0) } }
                        case .meetup(let meetup):
                            NavigationLink { MeetupDetailView(meetupID: meetup.id) } label: {
                                Card { AgendaMeetupRow(meetup: meetup) }
                            }.buttonStyle(.plain)
                        }
                    }
                }
            }
        }.navigationTitle("Plan")
            .safeAreaInset(edge: .bottom) {
                if canEditAgenda {
                    HStack {
                        Spacer()
                        Button { editEntry = .add(editingMode) } label: {
                            Image(systemName: "plus")
                                .font(.title2.weight(.medium))
                                .frame(width: 56, height: 56)
                                .foregroundStyle(.white)
                                .background(SetSyncStyle.accent, in: Circle())
                                .shadow(color: .black.opacity(0.15), radius: 5, y: 2)
                        }
                        .accessibilityLabel(store.scope == .group ? "Add an event to the group schedule" : "Add an event to my schedule")
                        .accessibilityIdentifier("plan.addEvent")
                        .disabled(!store.writable)
                    }.padding(.horizontal, 20).padding(.vertical, 8)
                }
            }
            .sheet(isPresented: $describe) { DescribeRequestView() }
            .sheet(isPresented: $options) { ScheduleOptionsView { options = false } }
            .sheet(item: $editEntry) { entry in
                switch entry {
                case .add(let mode): PersonalPlanEditor(mode: mode, adding: true)
                case .event(let mode, let item): PersonalPlanEditor(mode: mode, selectedItem: item)
                }
            }
            .navigationDestination(isPresented: Binding(get: { timelinePerformance != nil }, set: { if !$0 { timelinePerformance = nil } })) {
                if let timelinePerformance { PerformanceDetailView(performance: timelinePerformance) }
            }
            .sheet(isPresented: $meetup) { MeetupForm() }
            .sheet(item: $selectedProposal) { MeetupProposalView(proposalID: $0.id) }
            .sheet(isPresented: Binding(get: { history != nil }, set: { if !$0 { history = nil } })) {
                if let history { PlanHistoryView(scope: history) }
            }
            .sheet(isPresented: $fixing) { TimingFixView(walkMinutes: walkingMinutes) }
            .alert("Create an empty plan", isPresented: $manual) {
                TextField("Plan name", text: $planName)
                Button("Create") { Task { await store.perform { try await store.createSchedule(name: planName.nonempty ?? "Festival plan") } } }
                Button("Cancel", role: .cancel) {}
            } message: { Text("After creating the plan, use the + button to add performances and breaks to your own schedule.") }
            .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
    }
    @ViewBuilder private var planActions: some View {
        Button { history = store.scope } label: { Label("History", systemImage: "clock.arrow.circlepath") }.disabled(store.offline)
        Button { describe = true } label: { Label("Describe", systemImage: "sparkles") }.disabled(!store.writable)
        Button { compare() } label: { Label("Compare", systemImage: "rectangle.split.2x1") }.disabled(store.options.isEmpty && !store.writable)
        Button { Task { await store.perform { try await store.saveOffline() } } } label: { Label("Save offline", systemImage: "arrow.down.circle") }.disabled(store.offline || store.busy)
    }
    /// The row the editor should open, or nil when the entry can't be edited from this scope.
    /// In the group view, entries that exist only in someone's personal plan are read-only, and
    /// shared ones open with the organizer's own row rather than the merged attendance times.
    private func editableItem(_ item: ScheduleItem) -> ScheduleItem? {
        guard canEditAgenda else { return nil }
        guard store.scope == .group else { return item }
        guard item.isInherited != false else { return nil }
        return store.groupItems.first { $0.id == item.id } ?? item
    }

    private func selectTimelineItem(_ item: ScheduleItem) {
        if let editable = editableItem(item) {
            if store.writable { editEntry = .event(editingMode, editable) }
        } else if let performance = store.performance(item) {
            timelinePerformance = performance
        }
    }

    @ViewBuilder private func scheduleRow(_ item: ScheduleItem) -> some View {
        let showsAttendees = store.scope == .group
        if let editable = editableItem(item) {
            Button { editEntry = .event(editingMode, editable) } label: {
                Card { AgendaRow(item: item, showsAttendees: showsAttendees) }
            }.buttonStyle(.plain).accessibilityLabel("Edit " + store.title(item)).disabled(!store.writable)
        } else if let performance = store.performance(item) {
            NavigationLink { PerformanceDetailView(performance: performance) } label: {
                Card { AgendaRow(item: item, showsAttendees: showsAttendees) }
            }.buttonStyle(.plain)
        } else {
            Card { AgendaRow(item: item, showsAttendees: showsAttendees) }
        }
        if item.itemType == "break", let marker = item.marker, let festivalID = store.festival?.id {
            NavigationLink {
                BreakMapLocationView(festivalID: festivalID, marker: marker, title: store.title(item), location: item.breakLocation)
            } label: {
                Label("View break on map", systemImage: "mappin")
            }.font(.caption)
        }
    }

    private func regenerateOptions() {
        Task { if await store.perform({ try await store.generate() }) { store.preferenceConfirmation = nil; options = true } }
    }

    private func compare() {
        if store.options.isEmpty {
            Task { if await store.perform({ try await store.generate() }) { store.preferenceConfirmation = nil; options = true } }
        } else {
            options = true
        }
    }
}

private enum PlanEditEntry: Identifiable {
    case add(ScheduleEditingMode)
    case event(ScheduleEditingMode, ScheduleItem)

    var id: String {
        switch self {
        case .add: "add"
        case .event(_, let item): item.id
        }
    }
}

struct PlanHistoryView: View {
    let scope: PlanScope
    var scheduleID: String? = nil
    @Environment(AppStore.self) private var store
    @State private var revisions: [PersonalScheduleRevision]?
    @State private var error: String?

    var body: some View {
        SheetShell(title: scope == .group ? "Group plan history" : "Plan history") {
            Screen {
                if let error {
                    StatusBanner(title: "History unavailable", message: error, symbol: "exclamationmark.triangle")
                    Button("Retry") { Task { await load() } }
                } else if let revisions {
                    if revisions.isEmpty {
                        EmptyState(symbol: "clock.arrow.circlepath", title: "No saved changes", message: "Changes to your plans appear here after you save them.")
                    }
                    ForEach(revisions) { revision in
                        Card {
                            Text(FestivalClock.dateTime(revision.savedAt)).font(.headline)
                            if scope == .group {
                                Text("Edited by " + store.person(revision.userId)).font(.subheadline)
                            }
                            if let schedule = store.schedules.first(where: { $0.id == revision.scheduleId }) {
                                Text(schedule.name).font(.subheadline).foregroundStyle(.secondary)
                            }
                            ForEach(revision.changes.indices, id: \.self) { index in
                                let change = revision.changes[index]
                                VStack(alignment: .leading, spacing: 4) {
                                    if let before = change.before, let after = change.after {
                                        Label("Changed", systemImage: "arrow.left.arrow.right")
                                        detail(before, prefix: "Before")
                                        detail(after, prefix: "After")
                                        if before.marker != after.marker {
                                            Label(after.marker == nil ? "Map marker removed" : before.marker == nil ? "Map marker added" : "Map marker moved",
                                                  systemImage: "mappin")
                                        }
                                    } else if let after = change.after {
                                        Label("Added", systemImage: "plus.circle")
                                        detail(after)
                                    } else if let before = change.before {
                                        Label("Removed", systemImage: "minus.circle")
                                        detail(before)
                                    }
                                }
                            }
                        }
                    }
                } else {
                    ProgressView("Loading history")
                }
            }.task { await load() }
        }
    }

    private func detail(_ item: ScheduleRevisionItem, prefix: String? = nil) -> some View {
        let marker = item.marker.map { "Map marker (\(Int(($0.x * 100).rounded()))%, \(Int(($0.y * 100).rounded()))%)" }
        let title = [prefix, item.label, item.stage, item.location, marker].compactMap { $0 }.joined(separator: " · ")
        return Text("\(title)\n\(FestivalClock.day(item.startTime)) · \(FestivalClock.range(item.startTime, item.endTime))")
            .font(.subheadline).foregroundStyle(.secondary)
    }

    private func load() async {
        error = nil
        do {
            revisions = scope == .group ? try await store.groupHistory(scheduleID: scheduleID) : try await store.personalHistory()
        }
        catch is CancellationError { }
        catch { self.error = error.localizedDescription }
    }
}

struct AgendaMeetupRow: View {
    @Environment(AppStore.self) private var store
    let meetup: Meetup

    private var reply: String {
        switch store.meetupReplies[meetup.id] {
        case "yes": "Going"
        case "no": "Declined"
        case "maybe": "Maybe"
        default: "Awaiting your reply"
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Text(FestivalClock.time(meetup.meetupTime)).font(.caption.weight(.semibold))
                .frame(width: 73, alignment: .trailing)
            VStack(alignment: .leading, spacing: 5) {
                Label(meetup.title ?? meetup.location, systemImage: "person.2").font(.headline)
                if meetup.title != nil { Text(meetup.location).font(.subheadline).foregroundStyle(.secondary) }
                Text(reply).font(.caption).foregroundStyle(.secondary)
                if store.scope == .group, let count = meetup.acceptedCount {
                    Text("\(count) attending").font(.caption).foregroundStyle(.secondary)
                }
                if meetup.marker != nil {
                    Label("Map marker", systemImage: "mappin").font(.caption).foregroundStyle(.secondary)
                }
                if store.meetupProposals.contains(where: { $0.meetupId == meetup.id && $0.status == "pending" && $0.isCurrent }) {
                    Label("Change proposed", systemImage: "envelope.badge").font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
        }.padding(.vertical, 5)
    }
}
