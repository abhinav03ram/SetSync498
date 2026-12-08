import SwiftUI
struct PlanView: View {
    @Environment(AppStore.self) private var store
    @State private var describe = false
    @State private var options = false
    @State private var editEntry: PersonalEditEntry?
    @State private var meetup = false
    @State private var selectedProposal: MeetupChangeProposal?
    @State private var manual = false
    @State private var planName = "My festival plan"
    @State private var fixing = false
    @State private var history = false
    @AppStorage("walkingMinutes") private var walkingMinutes = 15
    private var issues: [TimingIssue] { AppStore.issues(items: store.personalItems, performances: store.performances, walkMinutes: walkingMinutes) }
    private var upcoming: ScheduleItem? {
        let now = store.isDemo ? FestivalClock.date(DemoFixture.timestamp("16:40"))! : Date()
        return store.visibleItems.first { (FestivalClock.date($0.endTime) ?? .distantPast) > now }
    }
    var body: some View {
        @Bindable var store = store
        Screen {
            FestivalHeader()
            if store.group == nil {
                EmptyState(symbol: "calendar.badge.plus", title: "Find your festival crew", message: "Create or join a group before building your plan.")
                PrimaryButton(title: "Go to groups") { store.tab = 2 }
            } else {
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
                        PrimaryButton(title: "Generate options", symbol: "sparkles", enabled: store.writable) { generate() }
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
                    Eyebrow("Next in \(store.scope == .mine ? "my plan" : "the group plan")")
                    if let next = upcoming {
                        NavigationLink { if let p = store.performance(next) { PerformanceDetailView(performance: p) } else { PlanningInputsView() } } label: {
                            Card { HStack { Text(store.title(next)).font(.title2.bold()); Spacer(); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary) }; Text(store.subtitle(next)).foregroundStyle(.secondary); Text(FestivalClock.range(next.startTime, next.endTime)).font(.headline); Label(store.attendance(next), systemImage: "person.2").font(.caption).foregroundStyle(.secondary) }
                        }.buttonStyle(.plain)
                    } else { Card { Text("Nothing else scheduled").font(.headline); Text("Add a performance or enjoy some free time.").font(.subheadline).foregroundStyle(.secondary) } }
                    HStack { Eyebrow("Next meetup"); Spacer(); Button { meetup = true } label: { Image(systemName: "plus.circle") }.accessibilityLabel("Create meetup").disabled(!store.writable) }
                    if let nextMeetup = store.meetups.filter({ $0.status == "planned" }).sorted(by: { $0.meetupTime < $1.meetupTime }).first {
                        NavigationLink { MeetupDetailView(meetupID: nextMeetup.id) } label: { Card { ActionRow(title: "\(FestivalClock.time(nextMeetup.meetupTime)) · \(nextMeetup.location)", subtitle: "Shared with your group") } }.buttonStyle(.plain)
                    } else { Card { Text("None planned").font(.headline); Text("Split up for a set? Pick a place to reunite.").font(.subheadline).foregroundStyle(.secondary); Button("Add meetup") { meetup = true }.disabled(!store.writable) } }
                    NavigationLink { MeetupListView() } label: { Label("All group meetups", systemImage: "mappin.and.ellipse") }
                    Eyebrow("Agenda · \(store.scope == .mine ? "my plan" : "group")")
                    if store.visibleItems.isEmpty { Card { Text("No agenda items yet").foregroundStyle(.secondary) } }
                    ForEach(store.visibleItems) { item in
                        if store.scope == .mine && !store.offline {
                            Button { editEntry = .event(item) } label: { Card { HStack { AgendaRow(item: item); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary) } } }.buttonStyle(.plain).accessibilityLabel("Edit attendance for " + store.title(item)).disabled(!store.writable)
                        } else {
                            NavigationLink { if let p = store.performance(item) { PerformanceDetailView(performance: p) } else { PlanningInputsView() } } label: { Card { HStack { AgendaRow(item: item); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary) } } }.buttonStyle(.plain)
                        }
                    }
                    NavigationLink { PlanningInputsView() } label: { Label("Planning inputs", systemImage: "slider.horizontal.3") }
                    NavigationLink { GroupPlansView() } label: { Label("Manage group plans", systemImage: "rectangle.stack") }
                }
            }
        }.navigationTitle("Plan")
            .safeAreaInset(edge: .bottom) {
                if store.scope == .mine && store.activeSchedule != nil {
                    HStack { Spacer(); Button { editEntry = .add } label: { Image(systemName: "plus").font(.title2.weight(.medium)).frame(width: 56, height: 56).foregroundStyle(.white).background(SetSyncStyle.accent, in: Circle()).shadow(color: .black.opacity(0.15), radius: 5, y: 2) }.accessibilityLabel("Add an event to my schedule").accessibilityIdentifier("plan.addEvent").disabled(!store.writable) }.padding(.horizontal, 20).padding(.vertical, 8)
                }
            }
            .sheet(isPresented: $describe) { DescribeRequestView() }
            .sheet(isPresented: $options) { ScheduleOptionsView { options = false } }
            .sheet(item: $editEntry) { entry in PersonalPlanEditor(selectedItem: entry.item, adding: entry.isAdd) }
            .sheet(isPresented: $meetup) { MeetupForm() }
            .sheet(item: $selectedProposal) { MeetupProposalView(proposalID: $0.id) }
            .sheet(isPresented: $history) { PersonalPlanHistoryView() }
            .sheet(isPresented: $fixing) { TimingFixView(walkMinutes: walkingMinutes) }
            .alert("Create an empty plan", isPresented: $manual) {
                TextField("Plan name", text: $planName)
                Button("Create") { Task { await store.perform { try await store.createSchedule(name: planName.nonempty ?? "Festival plan") } } }
                Button("Cancel", role: .cancel) {}
            } message: { Text("After creating the plan, use the + button to add performances and breaks to your own schedule.") }
            .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
    }
    @ViewBuilder private var planActions: some View {
        if store.scope == .mine {
            Button { history = true } label: { Label("History", systemImage: "clock.arrow.circlepath") }
        }
        Button { describe = true } label: { Label("Describe", systemImage: "sparkles") }.disabled(!store.writable)
        Button { generate() } label: { Label("Compare", systemImage: "rectangle.split.2x1") }.disabled(!store.writable)
        Button { Task { await store.perform { try await store.saveOffline() } } } label: { Label("Save offline", systemImage: "arrow.down.circle") }.disabled(store.offline || store.busy)
    }
    private func generate() { Task { if await store.perform({ try await store.generate() }) { options = true } } }
}

private enum PersonalEditEntry: Identifiable {
    case add, event(ScheduleItem)
    var id: String { switch self { case .add: "add"; case .event(let item): item.id } }
    var item: ScheduleItem? { if case .event(let item) = self { item } else { nil } }
    var isAdd: Bool { if case .add = self { true } else { false } }
}

private struct PersonalPlanHistoryView: View {
    @Environment(AppStore.self) private var store
    @State private var revisions: [PersonalScheduleRevision]?
    @State private var error: String?

    var body: some View {
        SheetShell(title: "Plan history") {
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
        let title = [prefix, item.label, item.stage, item.location].compactMap { $0 }.joined(separator: " · ")
        return Text("\(title)\n\(FestivalClock.day(item.startTime)) · \(FestivalClock.range(item.startTime, item.endTime))")
            .font(.subheadline).foregroundStyle(.secondary)
    }

    private func load() async {
        error = nil
        do { revisions = try await store.personalHistory() }
        catch is CancellationError { }
        catch { self.error = error.localizedDescription }
    }
}
