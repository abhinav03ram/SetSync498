import XCTest
import Foundation
@testable import SetSync

private final class ContractURLProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == "setsync.test" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let path = request.url!.path
        let status: Int
        let data: Data
        switch path {
        case "/api/v1/performances/search":
            let q = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "q" }?.value
            status = request.value(forHTTPHeaderField: "Authorization") == "Bearer test-session" && q == "Echo & Nova" ? 200 : 400
            data = Data("[]".utf8)
        case "/api/v1/groups/test/members/test":
            status = request.httpMethod == "DELETE" ? 204 : 400; data = Data()
        case "/api/v1/groups/test/preferences/artist":
            status = request.httpMethod == "PUT" && request.value(forHTTPHeaderField: "Content-Type") == "application/json" ? 200 : 400
            data = Data(#"{"id":"1","group_id":"test","user_id":"me","artist_id":"artist","priority":"must_see"}"#.utf8)
        default:
            status = 501; data = Data(#"{"code":"501","message":"Scheduling is not implemented"}"#.utf8)
        }
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
final class APIClientTests: XCTestCase {
    private func makeClient() -> APIClient {
        let session = URLSessionConfiguration.ephemeral
        session.protocolClasses = [ContractURLProtocol.self]
        return APIClient(configuration: APIConfiguration(baseURL: URL(string: "https://setsync.test/api/v1/")!), session: URLSession(configuration: session))
    }
    func testAuthorizationAndQueryEscaping() async throws {
        let client = makeClient(); await client.setToken("test-session")
        let performances: [Performance] = try await client.execute(APIRequest("performances/search", query: ["q": "Echo & Nova"]))
        XCTAssertTrue(performances.isEmpty)
    }
    func testEmptyDeleteResponse() async throws {
        let _: EmptyResponse = try await makeClient().execute(APIRequest("groups/test/members/test", method: "DELETE"))
    }
    func testWritesUsePlannedMethodAndJSON() async throws {
        let result: ArtistPreference = try await makeClient().execute(try .write("groups/test/preferences/artist", method: "PUT", ArtistPreferenceRequest(priority: "must_see")))
        XCTAssertEqual(result.priority, "must_see")
    }
    func testServerFailureDoesNotReturnMockSuccess() async throws {
        do {
            let _: [Schedule] = try await makeClient().execute(APIRequest("groups/test/schedules"))
            XCTFail("501 must remain a visible failure")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "501")
            XCTAssertEqual(error.localizedDescription, "Scheduling is not implemented")
        }
    }
}
