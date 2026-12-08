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
    @State private var recommendations: [Artist] = []
    @State private var hasLoaded = false
    @State private var choices: [String: Priority] = [:]
    @State private var applied = false
    @State private var connected = false
    @State private var imported: [Artist] = []
    @State private var replaceExisting = false
    @State private var importSummary: String?
    @State private var importing = false
    private func festivalArtistID(_ artist: Artist) -> String? { SpotifyMatching.festivalArtistID(for: artist, recommendations: recommendations, lineupIDs: Set(store.performances.map(\.artistId))) }
    private var applicable: [Artist] { artists.filter { artist in festivalArtistID(artist).map { (replaceExisting || store.priority($0) == nil) } == true && choices[artist.id] != nil } }
    var body: some View {
        SheetShell(title: !hasLoaded ? "Spotify" : "From Spotify") {
            Screen {
                Image(systemName: "music.note").font(.system(size: 45, weight: .light)).padding(24).background(SetSyncStyle.accent.opacity(0.1), in: Circle()).frame(maxWidth: .infinity)
                if !imported.isEmpty {
                    Card {
                        Text("Imported Spotify artists · \(imported.count)").font(.headline)
                        ForEach(imported) { artist in Text(artist.name) }
                        Text("Saved to your account. Only artists with festival performances appear in the lineup.").font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let importSummary { Text(importSummary).font(.subheadline) }
                if !hasLoaded {
                    Text("Bring your favorites along").font(.title.bold())
                    Text("Connect Spotify to find artists you listen to who are playing your festival. Review every suggestion before saving it.").foregroundStyle(.secondary)
                    Card { Label("Top artists and recent listening", systemImage: "headphones"); Text("Authorization opens Spotify’s secure sign-in. SetSync never asks for your Spotify password.").font(.footnote).foregroundStyle(.secondary) }
                    if store.isDemo { StatusBanner(title: "Demo connection", message: "Uses fictional listening data. No Spotify account is accessed.", symbol: "info.circle") }
                    if connected { Label("Saved Spotify connection available", systemImage: "checkmark.circle").font(.subheadline).foregroundStyle(SetSyncStyle.accent) }
                    PrimaryButton(title: connected ? "Load from Spotify" : "Connect Spotify", symbol: "arrow.up.right", enabled: store.writable) { connect() }
                } else {
                    Label(store.isDemo ? "Demo suggestions" : "Spotify connected", systemImage: "checkmark.circle").foregroundStyle(SetSyncStyle.accent)
                    Text("Your top artists from Spotify").font(.title2.bold())
                    Text("Import artist information from your listening history. Festival matches can also receive preferences; your manual choices are preserved.").font(.subheadline).foregroundStyle(.secondary)
                    let matches = artists.filter { festivalArtistID($0) != nil }.count
                    Text("\(matches) festival matches out of \(artists.count) Spotify artists").font(.headline)
                    if matches == 0 { Text("None of these artists have performances at this festival. Import saves your artist collection; it does not add performances or change your plan.").foregroundStyle(.secondary) }
                    Toggle("Replace my existing priorities for matched artists", isOn: $replaceExisting).disabled(applied || importing)
                    ForEach(Array(artists.enumerated()), id: \.element.id) { index, artist in
                        Card {
                            HStack { Text("\(index + 1).").foregroundStyle(.secondary); Text(artist.name).font(.headline); Spacer() }
                            if let localID = festivalArtistID(artist), let existing = store.priority(localID), !replaceExisting { Label("Your choice: \(existing.title)", systemImage: "lock").font(.caption).foregroundStyle(.secondary) }
                            else if festivalArtistID(artist) != nil { PriorityPicker(selected: choices[artist.id]) { choices[artist.id] = $0 }.disabled(applied) }
                            else { Text("Not in this festival’s lineup · artist data can still be imported").font(.caption).foregroundStyle(.secondary) }
                        }
                    }
                    if artists.isEmpty { Text("Spotify returned no top artists for this account.").foregroundStyle(.secondary) }
                    if importing {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text("Importing artists…")
                        }
                        .frame(maxWidth: .infinity, alignment: .center)
                        .padding(.vertical, 6)
                    }
                    PrimaryButton(title: applied ? "Artists imported" : "Import \(artists.count) artists", enabled: store.writable && !applied && !importing && !artists.isEmpty) {
                        importing = true
                        let selected = applicable
                        Task {
                            defer { importing = false }
                            if await store.perform({
                                let saved: [Artist] = try await store.repository.execute(try .write("spotify/import", SpotifyImportRequest(artistIds: artists.map { $0.spotifyId ?? $0.id })))
                                var collection = Dictionary(imported.map { ($0.id, $0) }, uniquingKeysWith: { _, new in new })
                                for artist in saved { collection[artist.id] = artist }
                                imported = collection.values.sorted { $0.name < $1.name }
                                for artist in selected { if let localID = festivalArtistID(artist) { try await store.setPriority(localID, choices[artist.id]) } }
                            }) {
                                applied = true
                                importSummary = "\(artists.count) artists imported; \(selected.count) festival preferences saved. Existing priorities are preserved unless you choose to replace them."
                                store.notice = importSummary
                            }
                        }
                    }
                }
            }
        }.task {
            guard !store.offline else { return }
            // Saved app data must load independently of provider authorization status.
            await store.perform {
                imported = try await store.repository.execute(APIRequest("spotify/imported"))
            }
            await store.perform {
                let status: SpotifyConnectionStatus = try await store.repository.execute(APIRequest("spotify/status"))
                connected = status.connected
            }
        }
    }
    private func connect() {
        Task {
            await store.perform {
                let status: SpotifyConnectionStatus = try await store.repository.execute(APIRequest("spotify/status"))
                connected = status.connected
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
                var query: [String: String] = [:]
                if let festival = store.festival { query["festival_id"] = festival.id }
                if let group = store.selectedGroupID { query["group_id"] = group }
                recommendations = try await store.repository.execute(APIRequest("spotify/recommendations", query: query))
                var seen = Set<String>()
                artists = Array(listening.filter { seen.insert($0.spotifyId ?? $0.id).inserted }.prefix(50))
                for (index, artist) in artists.enumerated() {
                    if let localID = festivalArtistID(artist) { choices[artist.id] = index < 2 ? .mustSee : .interested; store.artistNames[localID] = artist.name }
                }
                hasLoaded = true

            }
        }
    }
}
