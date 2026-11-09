import SwiftUI
struct LineupView: View {
    let repository: any SetSyncRepository
    @State private var items: [Festival] = []
    @State private var error: String?
    var body: some View {
        NavigationStack {
            List {
                if let error { Text(error).foregroundStyle(.red) }
                if items.isEmpty && error == nil { Text("No lineup items yet") }
                ForEach(items) { Text($0.name) }
            }
            .navigationTitle("Lineup")
            .task {
                do { items = try await repository.festivals() }
                catch { self.error = String(describing: error) }
            }
        }
    }
}
