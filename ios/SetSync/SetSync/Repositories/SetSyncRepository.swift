import Foundation
protocol SetSyncRepository: Sendable {
    func festivals() async throws -> [Festival]
    func performances(festivalID: String) async throws -> [Performance]
    func groups() async throws -> [Group]
    func schedules(groupID: String) async throws -> [Schedule]
}
