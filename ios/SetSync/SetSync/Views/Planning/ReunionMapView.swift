import SwiftUI

struct ReunionMapView: View {
    @Environment(AppStore.self) private var store
    @State private var pages: [FestivalMap] = []
    @State private var selectedImage: CGImage?
    @State private var renderedRevision: String?
    @State private var selectedRevision: String?
    @State private var loading = true
    @State private var error: String?

    private var meetups: [Meetup] {
        store.meetups.filter { $0.groupId == store.selectedGroupID && $0.status != "cancelled" }
            .sorted { FestivalClock.before($0.meetupTime, $1.meetupTime) }
    }

    private var pinnedBreaks: [ScheduleItem] {
        store.visibleItems.filter { $0.itemType == "break" && $0.marker != nil }
    }

    private var revisionKey: [String] {
        Set(meetups.compactMap { $0.marker?.mapId } + pinnedBreaks.compactMap { $0.marker?.mapId }).sorted()
    }

    var body: some View {
        Screen {
            if loading { ProgressView("Loading festival map") }
            if pages.count > 1 {
                Picker("Map revision", selection: $selectedRevision) {
                    ForEach(Array(pages.enumerated()), id: \.element.id) { index, page in
                        Text(index == 0 && isCurrent(page.id) ? "Current map" : "Earlier map \(index + 1)").tag(Optional(page.id))
                    }
                }.pickerStyle(.menu)
            }
            if let selectedRevision {
                if renderedRevision == selectedRevision, let selectedImage {
                    FestivalMapView(image: selectedImage, pins: pins(for: selectedRevision), linksToMeetups: true)
                } else if renderedRevision == selectedRevision {
                    Text("This map image is unreadable. The pinned locations are listed below.")
                        .foregroundStyle(.secondary)
                }
            } else if !loading && error == nil {
                Text(store.offline ? "No festival map was included in this saved schedule." : "No festival map has been uploaded.")
                    .foregroundStyle(.secondary)
            }
            if let error {
                Text(error).foregroundStyle(.secondary)
                if !store.offline { Button("Retry") { Task { await load() } } }
            }
            if meetups.isEmpty && pinnedBreaks.isEmpty {
                Text("No group meetups or pinned breaks to show.").foregroundStyle(.secondary)
            }
            ForEach(Array(meetups.enumerated()), id: \.element.id) { index, meetup in
                NavigationLink { MeetupDetailView(meetupID: meetup.id) } label: {
                    Card {
                        Text(meetup.marker == nil ? (meetup.title ?? meetup.location) : "\(index + 1). \(meetup.title ?? meetup.location)").font(.headline)
                        if meetup.title != nil { Text(meetup.location) }
                        Text(FestivalClock.dateTime(meetup.meetupTime))
                        if let reply = store.meetupReplies[meetup.id] {
                            Text(reply == "yes" ? "Going" : reply == "no" ? "Can’t go" : "Maybe")
                        }
                        if let pin = meetup.marker {
                            if !pages.contains(where: { $0.id == pin.mapId }) && !loading {
                                Text("Pin image unavailable").font(.caption).foregroundStyle(.secondary)
                            } else if !isCurrent(pin.mapId) && !loading {
                                Text("Pinned on an earlier map. Move the pin to show it on the current map.")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        } else {
                            Text("No map pin").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }.buttonStyle(.plain)
            }
            ForEach(pinnedBreaks) { item in
                if let marker = item.marker, let festivalID = store.festival?.id {
                    NavigationLink {
                        BreakMapLocationView(festivalID: festivalID, marker: marker,
                                             title: store.title(item), location: item.breakLocation)
                    } label: {
                        Card {
                            Label(store.title(item), systemImage: "cup.and.saucer.fill").font(.headline)
                            if let location = item.breakLocation { Text(location) }
                            Text(FestivalClock.range(item.startTime, item.endTime))
                            if !loading && !pages.contains(where: { $0.id == marker.mapId }) {
                                Text("Pin image unavailable").font(.caption).foregroundStyle(.secondary)
                            } else if !loading && !isCurrent(marker.mapId) {
                                Text("Pinned on an earlier map.").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }.buttonStyle(.plain)
                }
            }
        }
        .navigationTitle("Reunion Map").navigationBarTitleDisplayMode(.inline)
        .task(id: [store.selectedGroupID ?? "", String(store.offline)] + revisionKey) { await load() }
        .onChange(of: selectedRevision) { _, revision in
            if renderedRevision != revision { renderMap(revision) }
        }
        .refreshable {
            if !store.offline { await store.perform { try await store.refreshMeetupState() }; await load() }
        }
    }

    @State private var currentID: String?
    private func isCurrent(_ id: String) -> Bool { id == currentID }

    private func pins(for revision: String) -> [FestivalMapView.Pin] {
        let meetupPins: [FestivalMapView.Pin] = meetups.enumerated().compactMap { index, meetup in
            guard let marker = meetup.marker, marker.mapId == revision else { return nil }
            return .init(id: meetup.id, number: index + 1, marker: marker)
        }
        let breakPins: [FestivalMapView.Pin] = pinnedBreaks.compactMap { item in
            guard let marker = item.marker, marker.mapId == revision else { return nil }
            return .init(id: "break-" + item.id, number: nil, marker: marker, breakTitle: store.title(item))
        }
        return meetupPins + breakPins
    }

    private func renderMap(_ revision: String?) {
        selectedImage = pages.first(where: { $0.id == revision })?.decodedImage()
        renderedRevision = revision
    }

    private func load() async {
        guard let festivalID = store.festival?.id else { loading = false; return }
        let revisions = revisionKey
        error = nil
        pages = []
        selectedRevision = nil
        renderMap(nil)
        loading = true
        defer { if !Task.isCancelled { loading = false } }
        var current: FestivalMap?
        var unavailable = false
        do {
            current = try await store.festivalMap(festivalID: festivalID)
        } catch is CancellationError {
            return
        } catch {
            unavailable = true
        }
        var loaded = current.map { [$0] } ?? []
        for id in revisions where id != current?.id {
            do {
                if let map = try await store.festivalMap(festivalID: festivalID, revision: id) {
                    loaded.append(map)
                } else { unavailable = true }
            } catch is CancellationError {
                return
            } catch {
                unavailable = true
            }
        }
        guard !Task.isCancelled else { return }
        currentID = current?.id
        pages = loaded
        selectedRevision = loaded.first?.id
        renderMap(selectedRevision)
        if unavailable { error = "Some festival map images are unavailable. The pinned locations are listed below." }
    }
}
