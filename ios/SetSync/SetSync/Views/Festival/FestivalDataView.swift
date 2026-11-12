import SwiftUI
struct FestivalDataView: View {
    @Environment(AppStore.self) private var store
    @State private var day = ""
    @State private var add = false
    var body: some View {
        Screen {
            FestivalHeader()
            if store.isOrganizer { Eyebrow("Organizer · festival management") }
            if !store.days.isEmpty {
                Picker("Day", selection: $day) { Text("All days").tag(""); ForEach(store.days, id: \.self) { Text($0).tag($0) } }.pickerStyle(.menu)
            }
            ForEach(store.performances.filter { day.isEmpty || FestivalClock.dayKey($0.startTime) == day }.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { p in
                NavigationLink { PerformanceDetailView(performance: p, management: true) } label: { Card { ActionRow(title: store.artist(p.artistId), subtitle: "\(store.stage(p.stageId))\n\(FestivalClock.day(p.startTime)) · \(FestivalClock.range(p.startTime, p.endTime))") } }.buttonStyle(.plain)
            }
            if store.isOrganizer { PrimaryButton(title: "Add performance", symbol: "plus", enabled: store.writable) { add = true } }
        }.navigationTitle("Festival data").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $add) { PerformanceForm() }
    }
}
struct PerformanceForm: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var existing: Performance? = nil
    @State private var artistID = ""
    @State private var stageID = ""
    @State private var start = Date()
    @State private var end = Date().addingTimeInterval(2700)
    var body: some View {
        SheetShell(title: existing == nil ? "Add performance" : "Edit performance") {
            Form {
                Section("Artist and stage") {
                    if store.isDemo {
                        Picker("Artist", selection: $artistID) { Text("Choose artist").tag(""); ForEach(DemoFixture.artists.keys.sorted(), id: \.self) { Text(store.artist($0)).tag($0) } }
                        Picker("Stage", selection: $stageID) { Text("Choose stage").tag(""); ForEach(DemoFixture.stages.keys.sorted(), id: \.self) { Text(store.stage($0)).tag($0) } }
                    } else {
                        TextField("Artist UUID", text: $artistID).textInputAutocapitalization(.never).autocorrectionDisabled()
                        TextField("Stage UUID", text: $stageID).textInputAutocapitalization(.never).autocorrectionDisabled()
                        Text("Use existing festival artist and stage IDs. The API currently provides IDs instead of a searchable artist/stage directory.").font(.caption)
                    }
                }
                Section("Published time · \(FestivalClock.zoneName)") {
                    DatePicker("Start", selection: $start)
                    DatePicker("End", selection: $end)
                    if end <= start { Text("End time must be after start time.").foregroundStyle(.red) }
                }
                Section {
                    Text(existing == nil ? "New performances save directly to the festival lineup. They aren’t added to anyone’s plan automatically." : "Changing a published performance can affect existing plans. Check the times before saving.").font(.footnote)
                    PrimaryButton(title: "Save performance", enabled: store.writable && UUID(uuidString: artistID) != nil && UUID(uuidString: stageID) != nil && end > start) {
                        Task { if await store.perform({ try await store.savePerformance(existing: existing, artistID: artistID, stageID: stageID, start: start, end: end) }) { dismiss() } }
                    }
                }
            }.environment(\.timeZone, FestivalClock.zone)
                .onAppear { if let existing { artistID = existing.artistId; stageID = existing.stageId; start = FestivalClock.date(existing.startTime) ?? Date(); end = FestivalClock.date(existing.endTime) ?? start.addingTimeInterval(2700) } else if let first = store.performances.first { start = FestivalClock.date(first.startTime) ?? Date(); end = start.addingTimeInterval(2700) } }
        }
    }
}
struct PerformanceDetailView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let performance: Performance
    var management = false
    @State private var editing = false
    @State private var editPlan = false
    @State private var deleting = false
    var body: some View {
        Screen {
            Text(store.artist(performance.artistId)).font(.largeTitle.bold())
            Text("\(store.stage(performance.stageId))\n\(FestivalClock.day(performance.startTime)) · \(FestivalClock.range(performance.startTime, performance.endTime))").font(.title3).foregroundStyle(.secondary)
            Card {
                Eyebrow("Who is going")
                Text(store.groupItems.contains { $0.performanceId == performance.id } ? "Included in the group plan" : "Not in the group plan")
                Divider()
                Text(store.personalItems.contains { $0.performanceId == performance.id } ? "My plan · attending" : "My plan · not attending")
                Text("Whole-set attendance. Published times remain unchanged when you edit your own plan.").font(.caption).foregroundStyle(.secondary)
            }
            if store.offline { StatusBanner(title: "Saved festival information", message: "Reconnect to edit attendance. This copy may not include recent changes.", symbol: "wifi.slash") }
            PrimaryButton(title: "Edit my attendance", enabled: store.writable && store.activeSchedule != nil) { editPlan = true }
            if management && store.isOrganizer {
                Button("Edit published performance") { editing = true }.disabled(!store.writable)
                Button("Delete performance", role: .destructive) { deleting = true }.disabled(!store.writable)
            }
        }.navigationTitle("Performance").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $editing) { PerformanceForm(existing: performance) }
            .sheet(isPresented: $editPlan) { PersonalPlanEditor(selectedItem: store.personalItems.first { $0.performanceId == performance.id }, adding: !store.personalItems.contains { $0.performanceId == performance.id }) }
            .confirmationDialog("Delete this festival performance?", isPresented: $deleting, titleVisibility: .visible) {
                Button("Delete performance", role: .destructive) { Task { if await store.perform({ try await store.deletePerformance(performance) }) { dismiss() } } }
            } message: { Text("This can affect schedules using the performance. The server will validate whether it can be deleted.") }
    }
}
