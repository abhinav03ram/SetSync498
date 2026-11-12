import Foundation

/// Provider-imported artist IDs and festival artist IDs can differ. Only a
/// confirmed lineup match may receive a group preference.
enum SpotifyMatching {
    static func festivalArtistID(for artist: Artist, recommendations: [Artist], lineupIDs: Set<String>) -> String? {
        if lineupIDs.contains(artist.id) { return artist.id }
        return recommendations.first { match in
            lineupIDs.contains(match.id) &&
            ((artist.spotifyId != nil && artist.spotifyId == match.spotifyId) ||
             artist.name.trimmingCharacters(in: .whitespacesAndNewlines).caseInsensitiveCompare(match.name.trimmingCharacters(in: .whitespacesAndNewlines)) == .orderedSame)
        }?.id
    }
}
