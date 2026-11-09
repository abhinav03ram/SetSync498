import SwiftUI
struct ContentView: View {
    let repository: any SetSyncRepository
    var body: some View {
        TabView {
            PlanView(repository: repository).tabItem { Label("Plan", systemImage: "calendar") }
            LineupView(repository: repository).tabItem { Label("Lineup", systemImage: "music.mic") }
            GroupView(repository: repository).tabItem { Label("Group", systemImage: "person.3") }
        }
    }
}
#Preview { ContentView(repository: MockRepository()) }
