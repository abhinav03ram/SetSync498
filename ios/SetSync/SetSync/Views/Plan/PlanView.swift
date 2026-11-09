import SwiftUI
struct PlanView: View {
    let repository: any SetSyncRepository
    @State private var items: [Schedule] = []
    @State private var error: String?
    var body: some View {
        NavigationStack {
            List {
                if let error { Text(error).foregroundStyle(.red) }
                if items.isEmpty && error == nil { Text("No plan items yet") }
                ForEach(items) { Text($0.name) }
            }
            .navigationTitle("Plan")
            .task {
                do { items = try await repository.schedules(groupID: "00000000-0000-0000-0000-000000000032") }
                catch { self.error = String(describing: error) }
            }
        }
    }
}
