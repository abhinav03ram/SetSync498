import Foundation
struct APIConfiguration: Sendable {
    let baseURL: URL
    var configurationError: String? = nil
    static var local: APIConfiguration {
        let fallback = URL(string: "http://127.0.0.1:8000/api/v1/")!
        guard let raw = ProcessInfo.processInfo.environment["SETSYNC_API_BASE_URL"] else { return Self(baseURL: fallback) }
        guard let url = URL(string: raw), ["http", "https"].contains(url.scheme?.lowercased() ?? ""), url.host != nil else {
            return Self(baseURL: fallback, configurationError: "The server address is invalid. Check the app’s API configuration.")
        }
        return Self(baseURL: url)
    }
}
