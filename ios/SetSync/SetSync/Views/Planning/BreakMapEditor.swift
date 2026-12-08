import SwiftUI

struct BreakMapEditor: View {
    @Environment(AppStore.self) private var store
    let festivalID: String
    @Binding var marker: MapMarker?
    @State private var map: FestivalMap?
    @State private var image: CGImage?
    @State private var loading = true
    @State private var picking = false
    @State private var mapUnavailable = false

    var body: some View {
        SwiftUI.Group {
            if loading {
                ProgressView("Checking for festival map")
            } else if image != nil {
                Button {
                    picking = true
                } label: {
                    Label(marker == nil ? "Select location on map" : "Change map location", systemImage: "mappin")
                }.disabled(!store.writable)
            } else if mapUnavailable {
                Text("Couldn’t load the festival map. You can still enter a location.")
                    .font(.caption).foregroundStyle(.secondary)
                Button("Retry map download") { Task { await loadMap() } }
                    .disabled(!store.writable)
            }
            if let marker {
                if let map, marker.mapId != map.id {
                    Text("Pinned on an earlier map. Select a location on the current map to move the pin.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                NavigationLink {
                    BreakMapLocationView(festivalID: festivalID, marker: marker, title: "Break location")
                } label: {
                    Label("View on map", systemImage: "map")
                }
                Button("Remove map location", role: .destructive) { self.marker = nil }
                    .disabled(!store.writable)
            }
        }
        .task(id: festivalID) { await loadMap() }
        .sheet(isPresented: $picking) {
            if let map, let image {
                MapMarkerPicker(map: map, image: image, marker: marker) { marker = $0 }
            }
        }
    }

    private func loadMap() async {
        loading = true
        mapUnavailable = false
        defer { if !Task.isCancelled { loading = false } }
        do {
            let current = try await store.festivalMap(festivalID: festivalID)
            try Task.checkCancellation()
            map = current
            image = current?.decodedImage()
            mapUnavailable = current != nil && image == nil
        } catch is CancellationError {
            return
        } catch {
            mapUnavailable = true
            map = nil
            image = nil
        }
    }
}

struct BreakMapLocationView: View {
    let festivalID: String
    let marker: MapMarker
    let title: String
    var location: String? = nil

    var body: some View {
        Screen {
            if let location { Text(location).foregroundStyle(.secondary) }
            MapMarkerPreview(festivalID: festivalID, marker: marker, breakTitle: title)
        }.navigationTitle(title).navigationBarTitleDisplayMode(.inline)
    }
}
