import SwiftUI
struct LineupView: View {
    @Environment(AppStore.self) private var store
    @State private var search = ""
    @State private var day = ""
    @State private var stageID = ""
    @State private var mustOnly = false
    @State private var showSpotify = false
    @State private var results: [Performance]?
    @State private var searchError: String?
    private var filtered: [Performance] {
        (results ?? store.performances).filter { p in
            (day.isEmpty || FestivalClock.dayKey(p.startTime) == day) && (stageID.isEmpty || p.stageId == stageID) && (!mustOnly || store.priority(p.artistId) == .mustSee)
        }.sorted { FestivalClock.before($0.startTime, $1.startTime) }
    }
    private var artists: [String] { Array(Set(filtered.map(\.artistId))).sorted { store.artist($0) < store.artist($1) } }
    var body: some View {
        Screen {
            FestivalHeader()
            HStack {
                Menu { Button("All days") { day = "" }; ForEach(store.days, id: \.self) { date in Button(date) { day = date } } } label: { Label(day.isEmpty ? "All days" : day, systemImage: "calendar") }
                Spacer()
                Menu { Button("All stages") { stageID = "" }; ForEach(Array(Set(store.performances.map(\.stageId))).sorted(), id: \.self) { id in Button(store.stage(id)) { stageID = id } } } label: { Label(stageID.isEmpty ? "All stages" : store.stage(stageID), systemImage: "slider.horizontal.3") }
            }.font(.subheadline).buttonStyle(.bordered)
            Toggle(isOn: $mustOnly) { Label("Must See (\(store.myPreferences.filter { $0.priority == "must_see" }.count))", systemImage: "star.fill") }.toggleStyle(.button).buttonStyle(.bordered)
            if store.selectedGroupID != nil {
                Button { showSpotify = true } label: { Card { ActionRow(title: "Spotify artists", subtitle: "View imported artists and match festival favorites", symbol: "music.note") } }.buttonStyle(.plain).disabled(store.offline)
            }
            if let searchError { StatusBanner(title: "Search unavailable", message: searchError, symbol: "exclamationmark.triangle") }
            Eyebrow("Artists · your priority · \(artists.count)")
            if artists.isEmpty {
                EmptyState(symbol: "music.note.list", title: "No artists found", message: store.performances.isEmpty ? "Choose a festival from the Group tab to explore its lineup." : "Try another search or clear your filters.")
                if !store.performances.isEmpty { Button("Clear filters") { search = ""; day = ""; stageID = ""; mustOnly = false } }
            } else {
                Card {
                    ForEach(artists, id: \.self) { id in
                        NavigationLink { ArtistDetailView(artistID: id) } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 5) { Text(store.artist(id)).font(.headline); Text(filtered.filter { $0.artistId == id }.map { "\(store.stage($0.stageId)) · \(FestivalClock.time($0.startTime))" }.joined(separator: "\n")).font(.caption).foregroundStyle(.secondary) }
                                Spacer(); Text(store.priority(id)?.title ?? "Unrated").font(.caption.weight(.medium)).foregroundStyle(store.priority(id) == .mustSee ? SetSyncStyle.accent : .secondary); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
                            }.padding(.vertical, 4)
                        }.buttonStyle(.plain)
                        if id != artists.last { Divider() }
                    }
                }
            }
        }
        .navigationTitle("Lineup")
        .searchable(text: $search, prompt: "Search artists or stages")
        .task(id: "\(store.festival?.id ?? "")|\(search)|\(store.offline)") {
            searchError = nil
            guard let q = search.nonempty else { results = nil; return }
            if store.offline { results = store.performances.filter { store.artist($0.artistId).localizedCaseInsensitiveContains(q) || store.stage($0.stageId).localizedCaseInsensitiveContains(q) }; return }
            do {
                try await Task.sleep(for: .milliseconds(300)); try Task.checkCancellation()
                var query = ["q": q]; if let id = store.festival?.id { query["festival_id"] = id }
                // Include sets this group added; other groups' additions are never returned.
                if let group = store.selectedGroupID { query["group_id"] = group }
                let found: [Performance] = try await store.repository.execute(APIRequest("performances/search", query: query))
                try Task.checkCancellation(); results = found
            } catch is CancellationError {} catch { if !Task.isCancelled { searchError = error.localizedDescription; results = [] } }
        }
        .onChange(of: store.festival?.id) { _, _ in day = ""; stageID = ""; results = nil }
        .sheet(isPresented: $showSpotify) { SpotifyView() }
        .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
    }
}
struct ArtistDetailView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.openURL) private var openURL
    let artistID: String
    var body: some View {
        Screen {
            VStack(alignment: .leading, spacing: 12) {
                Image(systemName: "waveform").font(.system(size: 40, weight: .light)).frame(maxWidth: .infinity).padding(.vertical, 34).background(SetSyncStyle.accent.opacity(0.08), in: RoundedRectangle(cornerRadius: 20))
                Text(store.artist(artistID)).font(.largeTitle.bold())
                Text(store.isDemo ? "Sample artist · fictional festival lineup" : "Artist at \(store.festival?.name ?? "this festival")").foregroundStyle(.secondary)
            }
            Card {
                Eyebrow("Your artist preference")
                PriorityPicker(selected: store.priority(artistID)) { priority in
                    Task { await store.perform { try await store.changePreference(artistID, to: priority) } }
                }.disabled(!store.writable || store.group == nil)
                Text("Applies to every performance by this artist in your group.").font(.caption).foregroundStyle(.secondary)
                if store.priority(artistID) != nil { Button("Clear preference", role: .destructive) { Task { await store.perform { try await store.changePreference(artistID, to: nil) } } }.font(.caption).disabled(!store.writable) }
            }
            Eyebrow("Performances")
            ForEach(store.performances.filter { $0.artistId == artistID }.sorted { FestivalClock.before($0.startTime, $1.startTime) }) { p in
                NavigationLink { PerformanceDetailView(performance: p) } label: { Card { ActionRow(title: FestivalClock.range(p.startTime, p.endTime), subtitle: "\(FestivalClock.day(p.startTime)) · \(store.stage(p.stageId))") } }.buttonStyle(.plain)
            }
            Button { let q = store.artist(artistID).addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? ""; if let url = URL(string: "https://open.spotify.com/search/" + q) { openURL(url) } } label: { Label("Find on Spotify", systemImage: "arrow.up.right.square") }
        }.navigationTitle("Artist").navigationBarTitleDisplayMode(.inline)
    }
}
