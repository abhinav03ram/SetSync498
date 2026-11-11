import Foundation
protocol SetSyncRepository: Sendable {
    var isDemo: Bool { get }
    func setToken(_ token: String?) async
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T
    func festivals() async throws -> [Festival]
    func performances(festivalID: String) async throws -> [Performance]
    func groups() async throws -> [Group]
    func schedules(groupID: String) async throws -> [Schedule]
}
extension SetSyncRepository {
    func festivals() async throws -> [Festival] { try await execute(APIRequest("festivals")) }
    func performances(festivalID: String) async throws -> [Performance] { try await execute(APIRequest("festivals/\(festivalID)/performances")) }
    func groups() async throws -> [Group] { try await execute(APIRequest("groups")) }
    func schedules(groupID: String) async throws -> [Schedule] { try await execute(APIRequest("groups/\(groupID)/schedules")) }
}
