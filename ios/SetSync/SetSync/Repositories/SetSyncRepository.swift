import Foundation
protocol SetSyncRepository: Sendable {
    var isDemo: Bool { get }
    func setToken(_ token: String?) async
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T
    func festivals() async throws -> [Festival]
    func performances(festivalID: String) async throws -> [Performance]
    func groups() async throws -> [Group]
    func festivalMap(festivalID: String, revision: String?) async throws -> FestivalMap?
    func uploadFestivalMap(festivalID: String, upload: MapImageUpload) async throws
    func schedules(groupID: String) async throws -> [Schedule]
}
extension SetSyncRepository {
    func festivalMap(festivalID: String, revision: String? = nil) async throws -> FestivalMap? { nil }
    func uploadFestivalMap(festivalID: String, upload: MapImageUpload) async throws {
        throw APIError(code: "map_upload", message: "Festival map upload is unavailable.")
    }
    func festivals() async throws -> [Festival] { try await execute(APIRequest("festivals")) }
    func performances(festivalID: String) async throws -> [Performance] { try await execute(APIRequest("festivals/\(festivalID)/performances")) }
    func groups() async throws -> [Group] { try await execute(APIRequest("groups")) }
    func schedules(groupID: String) async throws -> [Schedule] { try await execute(APIRequest("groups/\(groupID)/schedules")) }
}
