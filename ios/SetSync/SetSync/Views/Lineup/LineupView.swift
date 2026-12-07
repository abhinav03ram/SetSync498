import SwiftUI
struct LineupView: View {
    private enum SortMode: Hashable {
        case time, artist
    }

    @Environment(AppStore.self) private var store
    @State private var filters = LineupFilters()
    @State private var sortMode: SortMode = .time
    @State private var showTimeRange = false
    @State private var rangeStart = Date()
    @State private var rangeEnd = Date()
    @State private var showSpotify = false
    @State private var results: [Performance]?
    @State private var searchError: String?
    private var filtered: [Performance] {
        (results ?? store.performances).filter {
            filters.includes($0, priority: store.priority($0.artistId))
        }.sorted { FestivalClock.before($0.startTime, $1.startTime) }
    }
    var body: some View {
        let performances = filtered
        Screen {
            FestivalHeader()
            HStack {
                Menu { Button("All days") { filters.day = "" }; ForEach(store.days, id: \.self) { date in Button(date) { filters.day = date } } } label: { Label(filters.day.isEmpty ? "All days" : filters.day, systemImage: "calendar") }
                Spacer()
                Menu { Button("All stages") { filters.stageID = "" }; ForEach(Array(Set(store.performances.map(\.stageId))).sorted(), id: \.self) { id in Button(store.stage(id)) { filters.stageID = id } } } label: { Label(filters.stageID.isEmpty ? "All stages" : store.stage(filters.stageID), systemImage: "slider.horizontal.3") }
            }.font(.subheadline).buttonStyle(.bordered)
            HStack {
                Toggle(isOn: $filters.mustOnly) { Label("Must See (\(store.myPreferences.filter { $0.priority == "must_see" }.count))", systemImage: "star.fill") }.toggleStyle(.button).buttonStyle(.bordered)
                Spacer()
                Button(action: editTimeRange) {
                    Label(filters.timeRange == nil ? "Any time" : "Time range set", systemImage: "clock")
                }.buttonStyle(.bordered).disabled(store.performances.isEmpty)
            }.font(.subheadline)
            if store.selectedGroupID != nil {
                Button { showSpotify = true } label: { Card { ActionRow(title: "Spotify artists", subtitle: "View imported artists and match festival favorites", symbol: "music.note") } }.buttonStyle(.plain).disabled(store.offline)
            }
            if let searchError { StatusBanner(title: "Search unavailable", message: searchError, symbol: "exclamationmark.triangle") }
            Picker("Sort lineup", selection: $sortMode) {
                Text("By time").tag(SortMode.time)
                Text("By artist (A–Z)").tag(SortMode.artist)
            }.pickerStyle(.segmented)
            if performances.isEmpty {
                EmptyState(symbol: "music.note.list", title: "No artists found", message: store.performances.isEmpty ? "Choose a festival from the Group tab to explore its lineup." : "Try another search or clear your filters.")
                if !store.performances.isEmpty { Button("Clear filters") { filters.reset(); results = nil; searchError = nil } }
            } else if sortMode == .time {
                Eyebrow("Performances · your priority · \(performances.count)")
                Card {
                    ForEach(performances) { performance in
                        lineupRow(artistID: performance.artistId, performances: [performance])
                        if performance.id != performances.last?.id { Divider() }
                    }
                }
            } else {
                let byArtist = Dictionary(grouping: performances, by: \.artistId)
                let artists = byArtist.keys.sorted { store.artist($0) < store.artist($1) }
                Eyebrow("Artists · your priority · \(artists.count)")
                Card {
                    ForEach(artists, id: \.self) { id in
                        lineupRow(artistID: id, performances: byArtist[id, default: []])
                        if id != artists.last { Divider() }
                    }
                }
            }
        }
        .navigationTitle("Lineup")
        .searchable(text: $filters.search, prompt: "Search artists or stages")
        .task(id: "\(store.festival?.id ?? "")|\(filters.search)|\(store.offline)") {
            searchError = nil
            guard let q = filters.search.nonempty else { results = nil; return }
            if store.offline { results = store.performances.filter { store.artist($0.artistId).localizedCaseInsensitiveContains(q) || store.stage($0.stageId).localizedCaseInsensitiveContains(q) }; return }
            do {
                try await Task.sleep(for: .milliseconds(300)); try Task.checkCancellation()
                var query = ["q": q]; if let id = store.festival?.id { query["festival_id"] = id }
                let found: [Performance] = try await store.repository.execute(APIRequest("performances/search", query: query))
                try Task.checkCancellation(); results = found
            } catch is CancellationError {} catch { if !Task.isCancelled { searchError = error.localizedDescription; results = [] } }
        }
        .onChange(of: store.festival?.id) { _, _ in
            filters.day = ""
            filters.stageID = ""
            filters.timeRange = nil
            showTimeRange = false
            results = nil
        }
        .sheet(isPresented: $showTimeRange) { timeRangeEditor }
        .sheet(isPresented: $showSpotify) { SpotifyView() }
        .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
    }

    private func lineupRow(artistID: String, performances: [Performance]) -> some View {
        let priority = store.priority(artistID)
        let times = performances.map {
            "\(store.stage($0.stageId)) · \(FestivalClock.range($0.startTime, $0.endTime))"
        }.joined(separator: "\n")
        return NavigationLink { ArtistDetailView(artistID: artistID) } label: {
            HStack {
                VStack(alignment: .leading, spacing: 5) {
                    Text(store.artist(artistID)).font(.headline)
                    Text(times).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Text(priority?.title ?? "Unrated")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(priority == .mustSee ? SetSyncStyle.accent : .secondary)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
            }.padding(.vertical, 4)
        }.buttonStyle(.plain)
    }

    private func editTimeRange() {
        if let range = filters.timeRange {
            rangeStart = range.lowerBound
            rangeEnd = range.upperBound
        } else {
            let first = store.performances
                .filter { filters.day.isEmpty || FestivalClock.dayKey($0.startTime) == filters.day }
                .compactMap { FestivalClock.date($0.startTime) }
                .min() ?? Date()
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = FestivalClock.zone
            rangeStart = calendar.dateInterval(of: .minute, for: first)?.start ?? first
            rangeEnd = rangeStart.addingTimeInterval(3600)
        }
        showTimeRange = true
    }

    private var timeRangeEditor: some View {
        let range = LineupFilters.timeRange(from: rangeStart, to: rangeEnd)
        return NavigationStack {
            Form {
                Section {
                    DatePicker("Start", selection: $rangeStart)
                    DatePicker("End", selection: $rangeEnd)
                } footer: {
                    Text(range == nil ? "End must be after start. Times are in \(FestivalClock.zoneName)." : "Times are in \(FestivalClock.zoneName).")
                }
                if filters.timeRange != nil {
                    Button("Clear time range") {
                        filters.timeRange = nil
                        showTimeRange = false
                    }
                }
            }
            .environment(\.timeZone, FestivalClock.zone)
            .navigationTitle("Time range")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { showTimeRange = false }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Apply") {
                        filters.timeRange = range
                        showTimeRange = false
                    }.disabled(range == nil)
                }
            }
        }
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
