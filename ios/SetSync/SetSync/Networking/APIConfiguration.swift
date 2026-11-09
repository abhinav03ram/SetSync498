import Foundation
struct APIConfiguration: Sendable {
    let baseURL: URL
    static let local = APIConfiguration(baseURL: URL(string: ProcessInfo.processInfo.environment["SETSYNC_API_BASE_URL"] ?? "http://127.0.0.1:8000/api/v1/")!)
}
