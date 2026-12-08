import SwiftUI
struct ContentView: View {
    @Environment(AppStore.self) private var store
    var body: some View {
        @Bindable var store = store
        SwiftUI.Group {
            if store.user == nil { AuthView() }
            else {
                VStack(spacing: 0) {
                    if store.offline {
                        HStack {
                            Label(store.savedAt.map { "Saved offline · \(FestivalClock.dateTime(FestivalClock.iso($0)))" }
                                  ?? "No connection · unsaved session", systemImage: "wifi.slash")
                                .font(.caption)
                            Spacer()
                            Button("Reconnect") { Task { await store.perform { try await store.reconnect() } } }
                                .font(.caption.bold())
                        }
                        .padding(10)
                        .background(.yellow.opacity(0.18))
                    } else if store.isDemo {
                        Text("DEMO · Fictional festival data")
                            .font(.caption2.weight(.semibold)).tracking(1).frame(maxWidth: .infinity)
                            .padding(5).background(SetSyncStyle.accent.opacity(0.09))
                    }
                    TabView(selection: $store.tab) {
                        NavigationStack { PlanView() }.tabItem { Label("Plan", systemImage: "calendar") }.tag(0)
                        NavigationStack { LineupView() }.tabItem { Label("Lineup", systemImage: "music.mic") }.tag(1)
                        NavigationStack { GroupView() }.tabItem { Label("Group", systemImage: "person.3") }.tag(2)
                    }
                }
            }
        }
        .tint(SetSyncStyle.accent)
        .overlay(alignment: .top) { if store.busy { ProgressView().padding(12).background(.regularMaterial, in: Capsule()).padding(.top, 8).accessibilityLabel("Loading") } }
        .safeAreaInset(edge: .bottom) {
            if let confirmation = store.preferenceConfirmation {
                PreferenceAppliedPopup(confirmation: confirmation).padding(.horizontal, 16).padding(.bottom, 8)
            } else if let notice = store.notice {
                HStack { Image(systemName: "checkmark.circle.fill"); Text(notice).font(.subheadline); Spacer(); Button { store.notice = nil } label: { Image(systemName: "xmark") }.accessibilityLabel("Dismiss notification") }
                    .padding(14).background(.regularMaterial).onTapGesture { store.notice = nil }
            }
        }
        .alert("Couldn’t complete the request", isPresented: Binding(get: { store.errorMessage != nil && store.sheetIDs.isEmpty }, set: { if !$0 { store.errorMessage = nil } })) {
            Button("OK") { store.errorMessage = nil }
        } message: { Text(store.errorMessage ?? "Please try again.") }
    }
}
#Preview { ContentView().environment(AppStore(repository: MockRepository())) }
