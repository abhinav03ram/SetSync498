import SwiftUI
import AuthenticationServices

@MainActor @Observable
final class SpotifyAuthorization: NSObject, ASWebAuthenticationPresentationContextProviding {
    var session: ASWebAuthenticationSession?
    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows).first(where: \.isKeyWindow) ?? ASPresentationAnchor()
    }
    func authorize(_ url: URL) async throws -> URL {
        try await withCheckedThrowingContinuation { continuation in
            let session = ASWebAuthenticationSession(url: url, callbackURLScheme: "setsync") { callback, error in
                if let callback { continuation.resume(returning: callback) }
                else { continuation.resume(throwing: error ?? URLError(.cancelled)) }
            }
            session.presentationContextProvider = self
            session.prefersEphemeralWebBrowserSession = true
            self.session = session
            if !session.start() { continuation.resume(throwing: APIError(code: "oauth", message: "Couldn’t open Spotify authorization.")); self.session = nil }
        }
    }
}
struct SpotifyView: View {
    @Environment(AppStore.self) private var store
    @State private var authorization = SpotifyAuthorization()
    @State private var artists: [Artist] = []
    @State private var choices: [String: Priority] = [:]
    @State private var applied = false
    @State private var connected = false
    private var applicable: [Artist] { artists.filter { artist in store.priority(artist.id) == nil && choices[artist.id] != nil } }
    var body: some View {
        SheetShell(title: artists.isEmpty ? "Connect Spotify" : "From Spotify") {
            Screen {
                Image(systemName: "music.note").font(.system(size: 45, weight: .light)).padding(24).background(SetSyncStyle.accent.opacity(0.1), in: Circle()).frame(maxWidth: .infinity)
                if artists.isEmpty {
                    Text("Bring your favorites along").font(.title.bold())
                    Text("Connect Spotify to find artists you listen to who are playing your festival. Review every suggestion before saving it.").foregroundStyle(.secondary)
                    Card { Label("Top artists and recent listening", systemImage: "headphones"); Text("Authorization opens Spotify’s secure sign-in. SetSync never asks for your Spotify password.").font(.footnote).foregroundStyle(.secondary) }
                    if store.isDemo { StatusBanner(title: "Demo connection", message: "Uses fictional listening data. No Spotify account is accessed.", symbol: "info.circle") }
                    PrimaryButton(title: connected ? "Load suggestions" : "Connect Spotify", symbol: "arrow.up.right", enabled: store.writable) { connect() }
                } else {
                    Label(store.isDemo ? "Demo suggestions" : "Spotify connected", systemImage: "checkmark.circle").foregroundStyle(SetSyncStyle.accent)
                    Text("Your top artists at this festival").font(.title2.bold())
                    Text("Your existing choices are preserved. Only unrated artists receive new preferences.").font(.subheadline).foregroundStyle(.secondary)
                    ForEach(Array(artists.enumerated()), id: \.element.id) { index, artist in
                        Card {
                            HStack { Text("\(index + 1).").foregroundStyle(.secondary); Text(artist.name).font(.headline); Spacer() }
                            if let existing = store.priority(artist.id) { Label("Your choice: \(existing.title)", systemImage: "lock").font(.caption).foregroundStyle(.secondary) }
                            else { PriorityPicker(selected: choices[artist.id]) { choices[artist.id] = $0 }.disabled(applied) }
                        }
                    }
                    PrimaryButton(title: applied ? "Suggestions applied" : "Apply \(applicable.count) suggestions", enabled: store.writable && !applied && !applicable.isEmpty) {
                        let selected = applicable
                        Task {
                            if await store.perform({
                                let _: [Artist] = try await store.repository.execute(try .write("spotify/import", SpotifyImportRequest(artistIds: selected.map { $0.spotifyId ?? $0.id })))
                                for artist in selected { try await store.setPriority(artist.id, choices[artist.id]) }
                            }) { applied = true; store.notice = "Spotify preferences saved" }
                        }
                    }
                }
            }
        }
    }
    private func connect() {
        Task {
            await store.perform {
                if !connected && !store.isDemo {
                    let response: SpotifyConnectResponse = try await store.repository.execute(APIRequest("spotify/connect"))
                    guard let url = URL(string: response.authorizationUrl), url.scheme == "https", url.host == "accounts.spotify.com" else { throw APIError(code: "oauth", message: "The server returned an invalid Spotify authorization URL.") }
                    let callback = try await authorization.authorize(url)
                    let query = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems ?? []
                    guard let code = query.first(where: { $0.name == "code" })?.value, let state = query.first(where: { $0.name == "state" })?.value else { throw APIError(code: "oauth", message: "Spotify authorization was cancelled or did not return code and state.") }
                    let _: ExplanationResponse = try await store.repository.execute(APIRequest("spotify/callback", query: ["code": code, "state": state]))
                }
                connected = true
                let listening: [Artist] = try await store.repository.execute(APIRequest("spotify/artists"))
                let recommendations: [Artist] = try await store.repository.execute(APIRequest("spotify/recommendations"))
                let lineup = Set(store.performances.map(\.artistId))
                var seen = Set<String>()
                artists = Array((listening + recommendations).filter { lineup.contains($0.id) && seen.insert($0.id).inserted }.prefix(5))
                for (index, artist) in artists.enumerated() { choices[artist.id] = index < 2 ? .mustSee : .interested; store.artistNames[artist.id] = artist.name }
                if artists.isEmpty { store.notice = "No matching Spotify artists in this festival lineup." }
            }
        }
    }
}
