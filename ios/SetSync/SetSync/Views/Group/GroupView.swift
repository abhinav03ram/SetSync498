import SwiftUI
struct GroupView: View {
    let repository: any SetSyncRepository
    @State private var items: [Group] = []
    @State private var error: String?
    var body: some View {
        NavigationStack {
            List {
                if let error { Text(error).foregroundStyle(.red) }
                if items.isEmpty && error == nil { Text("No group items yet") }
                ForEach(items) { Text($0.name) }
            }
            .navigationTitle("Group")
            .task {
                do { items = try await repository.groups() }
                catch { self.error = String(describing: error) }
            }
        }
    }
}
