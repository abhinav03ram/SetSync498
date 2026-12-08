struct APIRepository: SetSyncRepository {
    let isDemo = false
    let client: APIClient
    init(client: APIClient = APIClient()) { self.client = client }
    func festivalMap(festivalID: String, revision: String?) async throws -> FestivalMap? {
        let path = "festivals/\(festivalID)/map"
        let (data, response) = try await client.send(APIRequest(path, query: revision.map { ["revision": $0] } ?? [:]))
        if response.statusCode == 204 { return nil }
        guard let id = response.value(forHTTPHeaderField: "X-Map-Id"),
              revision == nil || revision == id,
              let contentType = response.value(forHTTPHeaderField: "Content-Type"),
              let image = try? MapImageUpload(data), image.contentType == contentType else {
            throw APIError(code: "map_download", message: "The festival map image could not be read.")
        }
        return FestivalMap(id: id, festivalId: festivalID, contentType: contentType, data: data)
    }
    func uploadFestivalMap(festivalID: String, upload: MapImageUpload) async throws {
        var request = APIRequest("festivals/\(festivalID)/map", method: "PUT", body: upload.data)
        request.contentType = upload.contentType
        _ = try await client.send(request)
    }
    func setToken(_ token: String?) async { await client.setToken(token) }
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T { try await client.execute(request) }
}
