import XCTest
@testable import SetSync

final class SpotifyMatchingTests: XCTestCase {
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
