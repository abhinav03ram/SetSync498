import SwiftUI
@main
struct SetSyncApp: App {
    @State private var store: AppStore
    init() {
        let live = !ProcessInfo.processInfo.arguments.contains("--demo")
        _store = State(initialValue: AppStore(repository: live ? APIRepository() : MockRepository()))
    }
    var body: some Scene { WindowGroup { ContentView().environment(store).task { store.observeConnectivity(); await store.start() } } }
}
