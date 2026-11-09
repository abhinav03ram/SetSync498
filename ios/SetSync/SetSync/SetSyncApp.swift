import SwiftUI
@main
struct SetSyncApp: App {
    let repository: any SetSyncRepository = ProcessInfo.processInfo.arguments.contains("--api") ? APIRepository() : MockRepository()
    var body: some Scene { WindowGroup { ContentView(repository: repository) } }
}
