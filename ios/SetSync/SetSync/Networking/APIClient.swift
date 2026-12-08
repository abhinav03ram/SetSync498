import Foundation

struct APIRequest: Sendable {
    let path: String
    var method = "GET"
    var query: [String: String] = [:]
    var body: Data?
    var contentType = "application/json"
    init(_ path: String, method: String = "GET", query: [String: String] = [:], body: Data? = nil) {
        self.path = path; self.method = method; self.query = query; self.body = body
    }
    static func write<T: Encodable>(_ path: String, method: String = "POST", _ body: T) throws -> Self {
        Self(path, method: method, body: try APIClient.encode(body))
    }
}
struct EmptyResponse: Codable, Sendable {}

actor APIClient {
    let configuration: APIConfiguration
    let session: URLSession
    private var token: String?
    init(configuration: APIConfiguration = .local, session: URLSession = .shared) {
        self.configuration = configuration; self.session = session
    }
    func setToken(_ value: String?) { token = value }
    func execute<T: Decodable & Sendable>(_ endpoint: APIRequest) async throws -> T {
        let (data, _) = try await send(endpoint)
        if T.self == EmptyResponse.self { return EmptyResponse() as! T }
        return try Self.decoder().decode(T.self, from: data)
    }
    func send(_ endpoint: APIRequest) async throws -> (Data, HTTPURLResponse) {
        if let error = configuration.configurationError { throw APIError(code: "configuration", message: error) }
        let url = configuration.baseURL.appendingPathComponent(endpoint.path)
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw URLError(.badURL) }
        if !endpoint.query.isEmpty { components.queryItems = endpoint.query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) } }
        guard let finalURL = components.url else { throw URLError(.badURL) }
        var request = URLRequest(url: finalURL)
        request.timeoutInterval = 30
        request.httpMethod = endpoint.method; request.httpBody = endpoint.body
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if endpoint.body != nil { request.setValue(endpoint.contentType, forHTTPHeaderField: "Content-Type") }
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        guard (200..<300).contains(http.statusCode) else {
            throw (try? Self.decoder().decode(APIError.self, from: data)) ?? APIError(code: String(http.statusCode), message: HTTPURLResponse.localizedString(forStatusCode: http.statusCode))
        }
        return (data, http)
    }
    func request<T: Decodable & Sendable>(_ path: String, method: String = "GET", body: Data? = nil) async throws -> T {
        try await execute(APIRequest(path, method: method, body: body))
    }
    static func decoder() -> JSONDecoder { let d = JSONDecoder(); d.keyDecodingStrategy = .convertFromSnakeCase; return d }
    static func encode<T: Encodable>(_ body: T) throws -> Data {
        let e = JSONEncoder(); e.keyEncodingStrategy = .convertToSnakeCase; return try e.encode(body)
    }
}
extension APIError: LocalizedError { var errorDescription: String? { message } }
