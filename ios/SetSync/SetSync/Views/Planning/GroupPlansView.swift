import SwiftUI
struct GroupPlansView: View {
    @Environment(AppStore.self) private var store
    @State private var renaming: Schedule?
    @State private var name = ""
    @State private var history: Schedule?
    @State private var activating: Schedule?
    var body: some View {
        Screen {
            Text("Shared plans").font(.title2.bold())
            Text("Choose the active plan, rename a saved plan, or review its history.").foregroundStyle(.secondary)
            ForEach(store.schedules) { schedule in
                Card {
                    HStack { Text(schedule.name).font(.headline); Spacer(); if schedule.isActive { Label("Active", systemImage: "checkmark.circle.fill").font(.caption).foregroundStyle(SetSyncStyle.accent) } }
                    Text("Created by \(store.person(schedule.createdBy))").font(.caption).foregroundStyle(.secondary)
                    if schedule.createdBy == store.user?.id || store.isOrganizer { Button("Rename") { renaming = schedule; name = schedule.name }.disabled(!store.writable) }
                    Button("History") { history = schedule }.disabled(store.offline)
                    if store.isOrganizer && !schedule.isActive { Button("Make active") { activating = schedule }.disabled(!store.writable) }
                }
            }
        }.navigationTitle("Group plans").navigationBarTitleDisplayMode(.inline)
            .sheet(item: $history) { schedule in PlanHistoryView(scope: .group, scheduleID: schedule.id) }
            .alert("Rename plan", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
                TextField("Plan name", text: $name)
                Button("Save") { if let renaming, let name = name.nonempty { Task { await store.perform { let _: Schedule = try await store.repository.execute(try .write(store.groupPath + "/schedules/" + renaming.id, method: "PATCH", ScheduleUpdateRequest(name: name, isActive: nil))); try await store.loadSelection() }; self.renaming = nil } } }
                Button("Cancel", role: .cancel) { renaming = nil }
            }
            .confirmationDialog("Switch the active plan for everyone?", isPresented: Binding(get: { activating != nil }, set: { if !$0 { activating = nil } }), titleVisibility: .visible) {
                Button("Make active") { if let activating { Task { await store.perform { let _: Schedule = try await store.repository.execute(try .write(store.groupPath + "/schedules/" + activating.id, method: "PATCH", ScheduleUpdateRequest(name: nil, isActive: true))); try await store.loadSelection() }; self.activating = nil } } }
            }
    }
}
