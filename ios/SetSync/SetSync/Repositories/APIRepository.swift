struct APIRepository: SetSyncRepository {
    let isDemo = false
    let client: APIClient
    init(client: APIClient = APIClient()) { self.client = client }
    func setToken(_ token: String?) async { await client.setToken(token) }
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T { try await client.execute(request) }
}
