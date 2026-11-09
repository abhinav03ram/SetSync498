struct APIRepository: SetSyncRepository {
    let client: APIClient
    init(client: APIClient = APIClient()) { self.client = client }
    func festivals() async throws -> [Festival] { try await client.request("festivals") }
    func performances(festivalID: String) async throws -> [Performance] { try await client.request("festivals/\(festivalID)/performances") }
    func groups() async throws -> [Group] { try await client.request("groups") }
    func schedules(groupID: String) async throws -> [Schedule] { try await client.request("groups/\(groupID)/schedules") }
}
