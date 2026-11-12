import XCTest
@testable import SetSync

final class SpotifyMatchingTests: XCTestCase {
    func testDemoImportedCollectionSurvivesRepeatedReadsAndImports() async throws {
        let repository = MockRepository()
        let empty: [Artist] = try await repository.execute(APIRequest("spotify/imported"))
        XCTAssertTrue(empty.isEmpty)
        let artists: [Artist] = try await repository.execute(APIRequest("spotify/artists"))
        let request = try APIRequest.write("spotify/import", SpotifyImportRequest(artistIds: artists.compactMap(\.spotifyId)))
        let saved: [Artist] = try await repository.execute(request)
        let _: [Artist] = try await repository.execute(request)
        let restored: [Artist] = try await repository.execute(APIRequest("spotify/imported"))
        XCTAssertEqual(Set(restored.map(\.id)), Set(saved.map(\.id)))
        XCTAssertEqual(restored.count, saved.count)
        XCTAssertFalse(restored.isEmpty)
    }

    func testProviderIDMapsToOriginalFestivalArtistID() {
        let imported = Artist(id: "imported", name: "Nova", spotifyId: "provider-id")
        let festival = Artist(id: "festival", name: "Nova", spotifyId: "provider-id")
        XCTAssertEqual(SpotifyMatching.festivalArtistID(for: imported, recommendations: [festival], lineupIDs: ["festival"]), "festival")
    }
    func testUnmatchedArtistsRemainUnmatched() {
        let imported = Artist(id: "imported", name: "Other artist", spotifyId: "provider-other")
        let festival = Artist(id: "festival", name: "Nova", spotifyId: "provider-nova")
        XCTAssertNil(SpotifyMatching.festivalArtistID(for: imported, recommendations: [festival], lineupIDs: ["festival"]))
    }
    func testMissingProviderIDsDoNotCreateFalseMatch() {
        let imported = Artist(id: "imported", name: "Other artist", spotifyId: nil)
        let festival = Artist(id: "festival", name: "Nova", spotifyId: nil)
        XCTAssertNil(SpotifyMatching.festivalArtistID(for: imported, recommendations: [festival], lineupIDs: ["festival"]))
    }
    func testRecommendationMustActuallyBeInSelectedLineup() {
        let imported = Artist(id: "imported", name: "Nova", spotifyId: "provider-id")
        let otherFestival = Artist(id: "elsewhere", name: "Nova", spotifyId: "provider-id")
        XCTAssertNil(SpotifyMatching.festivalArtistID(for: imported, recommendations: [otherFestival], lineupIDs: ["festival"]))
    }
}
