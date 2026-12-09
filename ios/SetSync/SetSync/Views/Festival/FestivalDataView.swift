import SwiftUI
struct FestivalDataView: View {
    @Environment(AppStore.self) private var store
    @State private var day = ""
    @State private var add = false
    @State private var managingMap: Festival?
    var body: some View {
        Screen {
            FestivalHeader()
            if let festival = store.festival, festival.createdBy == store.user?.id, !store.offline {
                Button("Manage festival", systemImage: "gearshape") { managingMap = festival }
                    .disabled(!store.writable)
            }
            if store.canAddPerformances { Eyebrow("Your group’s lineup") }
            if !store.days.isEmpty {
                Picker("Day", selection: $day) { Text("All days").tag(""); ForEach(store.days, id: \.self) { Text($0).tag($0) } }.pickerStyle(.menu)
            }
            ForEach(store.performances.filter { day.isEmpty || FestivalClock.dayKey($0.startTime) == day }.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { p in
                NavigationLink { PerformanceDetailView(performance: p, management: true) } label: { Card { ActionRow(title: store.artist(p.artistId), subtitle: "\(store.stage(p.stageId))\n\(FestivalClock.day(p.startTime)) · \(FestivalClock.range(p.startTime, p.endTime))" + (p.isGroupAdded ? "\nAdded by your group" : "")) } }.buttonStyle(.plain)
            }
            if store.canAddPerformances {
                PrimaryButton(title: "Add performance", symbol: "plus", enabled: store.writable) { add = true }
                Text("Sets you add only appear in your group’s lineup and plans. Other groups at this festival won’t see them.").font(.footnote).foregroundStyle(.secondary)
            } else {
                Text("Join or create a group to add performances to your lineup.").font(.footnote).foregroundStyle(.secondary)
            }
        }.navigationTitle("Festival data").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $add) { PerformanceForm() }
            .sheet(item: $managingMap) { FestivalMapManagementView(festival: $0) }
    }
}
struct PerformanceForm: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var existing: Performance? = nil
    @State private var artist: Artist?
    @State private var stageID = ""
    @State private var start = Date()
    @State private var end = Date().addingTimeInterval(2700)
    @State private var choosingArtist = false
    @State private var addingStage = false
    @State private var newStageName = ""
    var body: some View {
        SheetShell(title: existing == nil ? "Add performance" : "Edit performance") {
            Form {
                Section("Artist") {
                    Button { choosingArtist = true } label: {
                        LabeledContent("Artist") { Text(artist?.name ?? "Choose artist").foregroundStyle(artist == nil ? .secondary : .primary) }
                    }.accessibilityIdentifier("Choose artist")
                }
                Section {
                    Picker("Stage", selection: $stageID) {
                        Text("Choose stage").tag("")
                        ForEach(store.stages) { stage in Text(stage.groupId == nil ? stage.name : "\(stage.name) · your group").tag(stage.id) }
                    }
                    Button("Add a new stage…") { newStageName = ""; addingStage = true }.disabled(!store.writable)
                } header: { Text("Stage") } footer: { Text("Stages you add are only visible to your group.") }
                Section("Published time · \(FestivalClock.zoneName)") {
                    DatePicker("Start", selection: $start)
                    DatePicker("End", selection: $end)
                    if end <= start { Text("End time must be after start time.").foregroundStyle(.red) }
                }
                Section {
                    Text(existing == nil ? "This set is added to your group’s lineup only. It isn’t added to anyone’s plan automatically, and it can’t overlap another set on the same stage or by the same artist." : "Changing times moves this set in your group’s plans. It can’t overlap another set on the same stage or by the same artist.").font(.footnote)
                    PrimaryButton(title: "Save performance", enabled: store.writable && artist != nil && !stageID.isEmpty && end > start) {
                        guard let artist else { return }
                        Task { if await store.perform({ try await store.savePerformance(existing: existing, artistID: artist.id, stageID: stageID, start: start, end: end) }) { dismiss() } }
                    }
                }
            }.environment(\.timeZone, FestivalClock.zone)
                .sheet(isPresented: $choosingArtist) { ArtistPicker { artist = $0 } }
                .alert("New stage", isPresented: $addingStage) {
                    TextField("Stage name", text: $newStageName)
                    Button("Add") { Task { await store.perform { stageID = try await store.createStage(name: newStageName).id } } }
                    Button("Cancel", role: .cancel) {}
                } message: { Text("Only your group will see this stage.") }
                .onAppear {
                    if let existing {
                        artist = Artist(id: existing.artistId, name: store.artist(existing.artistId), spotifyId: nil)
                        stageID = existing.stageId; start = FestivalClock.date(existing.startTime) ?? Date(); end = FestivalClock.date(existing.endTime) ?? start.addingTimeInterval(2700)
                    } else if let first = store.performances.first { start = FestivalClock.date(first.startTime) ?? Date(); end = start.addingTimeInterval(2700) }
                }
        }
    }
}
/// Search every artist by name, or add a new one when nobody has that name yet.
struct ArtistPicker: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let onPick: (Artist) -> Void
    @State private var query = ""
    @State private var results: [Artist] = []
    @State private var searchError: String?
    /// Artists already on the group's lineup, shown before anything is typed.
    private var lineup: [Artist] {
        var seen = Set<String>()
        return store.performances.filter { seen.insert($0.artistId).inserted }
            .map { Artist(id: $0.artistId, name: store.artist($0.artistId), spotifyId: nil) }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }
    var body: some View {
        SheetShell(title: "Choose artist") {
            List {
                if let name = query.nonempty, !results.contains(where: { $0.name.caseInsensitiveCompare(name) == .orderedSame }) {
                    Section {
                        Button { create(name) } label: { Label("Add “\(name)” as a new artist", systemImage: "plus") }.disabled(!store.writable)
                    }
                }
                Section(query.nonempty == nil ? "On your lineup" : "Matching artists") {
                    ForEach(query.nonempty == nil ? lineup : results) { artist in
                        Button(artist.name) { pick(artist) }.foregroundStyle(.primary)
                    }
                }
                if let searchError { Text(searchError).font(.footnote).foregroundStyle(.red) }
            }
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search artists")
            .task(id: query) {
                searchError = nil
                guard let q = query.nonempty else { results = []; return }
                do {
                    try await Task.sleep(for: .milliseconds(300)); try Task.checkCancellation()
                    let found = try await store.searchArtists(q)
                    try Task.checkCancellation(); results = found
                } catch is CancellationError {} catch { if !Task.isCancelled { searchError = error.localizedDescription; results = [] } }
            }
        }
    }
    private func pick(_ artist: Artist) { onPick(artist); dismiss() }
    private func create(_ name: String) {
        Task { await store.perform { pick(try await store.findOrCreateArtist(name: name)) } }
    }
}
struct PerformanceDetailView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let performance: Performance
    var management = false
    var calendarItem: ScheduleItem?
    var editableSharedItem: ScheduleItem?
    @State private var editShared = false
    @State private var editing = false
    @State private var editPlan = false
    @State private var deleting = false
    var body: some View {
        Screen {
            Text(store.artist(performance.artistId)).font(.largeTitle.bold())
            Text("\(store.stage(performance.stageId))\n\(FestivalClock.day(performance.startTime)) · \(FestivalClock.range(performance.startTime, performance.endTime))").font(.title3).foregroundStyle(.secondary)
            if performance.isGroupAdded { Label("Added by your group · only your group sees this set", systemImage: "person.3").font(.footnote).foregroundStyle(.secondary) }
            if let calendarItem {
                Text(FestivalClock.range(calendarItem.startTime, calendarItem.endTime))
                    .font(.subheadline.weight(.medium))
                GroupCalendarAttendance(item: calendarItem)
                if let editableSharedItem {
                    Button("Edit shared event") { editShared = true }.disabled(!store.writable)
                        .sheet(isPresented: $editShared) { PersonalPlanEditor(mode: .group, selectedItem: editableSharedItem) }
                }
            } else {
                Card {
                    Eyebrow("Who is going")
                    Text(store.groupItems.contains { $0.performanceId == performance.id } ? "Included in the group plan" : "Not in the group plan")
                    Divider()
                    Text(store.personalItems.contains { $0.performanceId == performance.id } ? "My plan · attending" : "My plan · not attending")
                    Text("Whole-set attendance. Published times remain unchanged when you edit your own plan.").font(.caption).foregroundStyle(.secondary)
                }
            }
            if store.offline { StatusBanner(title: "Saved festival information", message: "Reconnect to edit attendance. This copy may not include recent changes.", symbol: "wifi.slash") }
            PrimaryButton(title: "Edit my attendance", enabled: store.writable && store.activeSchedule != nil) { editPlan = true }
            if management && store.canEdit(performance) {
                Button("Edit performance") { editing = true }.disabled(!store.writable)
                Button("Delete performance", role: .destructive) { deleting = true }.disabled(!store.writable)
            }
        }.navigationTitle("Performance").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $editing) { PerformanceForm(existing: performance) }
            .sheet(isPresented: $editPlan) { PersonalPlanEditor(selectedItem: store.personalItems.first { $0.performanceId == performance.id }, adding: !store.personalItems.contains { $0.performanceId == performance.id }) }
            .confirmationDialog("Delete this performance from your group’s lineup?", isPresented: $deleting, titleVisibility: .visible) {
                Button("Delete performance", role: .destructive) { Task { if await store.perform({ try await store.deletePerformance(performance) }) { dismiss() } } }
            } message: { Text("It will also be removed from your group’s plan and every member’s personal plan.") }
    }
}
