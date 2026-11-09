import XCTest
@testable import SetSync
final class SetSyncTests: XCTestCase {
    func testMockRepository() async throws {
        let festivals = try await MockRepository().festivals()
        XCTAssertEqual(festivals.count, 1)
        XCTAssertTrue(festivals[0].name.contains("fictional"))
    }
    func testSnakeCaseDecoding() throws {
        let data = Data(#"{"id":"1","name":"Alex","email":"alex@example.com","created_at":"2026-11-12T12:00:00Z"}"#.utf8)
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        XCTAssertEqual(try decoder.decode(User.self, from: data).name, "Alex")
    }
}
