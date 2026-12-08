import PhotosUI
import SwiftUI

struct FestivalMapView: View {
    let image: CGImage
    let pins: [Pin]
    var onTap: ((CGPoint, MapGeometry) -> Void)?
    var linksToMeetups = false

    struct Pin: Identifiable {
        let id: String
        let number: Int?
        let marker: MapMarker
        var breakTitle: String? = nil
    }

    var body: some View {
        GeometryReader { proxy in
            let layout = MapGeometry(image: CGSize(width: image.width, height: image.height), container: proxy.size)
            ZStack {
                Image(image, scale: 1, label: Text("Festival map"))
                    .resizable()
                    .frame(width: layout.rect.width, height: layout.rect.height)
                    .position(x: layout.rect.midX, y: layout.rect.midY)
                    .accessibilityIdentifier("festivalMapImage")
                if let onTap {
                    Color.clear.contentShape(Rectangle())
                        .gesture(SpatialTapGesture().onEnded { onTap($0.location, layout) })
                        .accessibilityHidden(true)
                }
                ForEach(pins) { pin in
                    SwiftUI.Group {
                        if let title = pin.breakTitle {
                            pinLabel(pin).accessibilityLabel(title).allowsHitTesting(false)
                        } else if linksToMeetups {
                            NavigationLink {
                                MeetupDetailView(meetupID: pin.id)
                            } label: {
                                pinLabel(pin)
                            }
                                .buttonStyle(.plain)
                                .accessibilityLabel(pin.number.map { "Meetup \($0)" } ?? "Meetup pin")
                        } else {
                            pinLabel(pin).allowsHitTesting(false)
                        }
                    }.position(layout.position(pin.marker))
                }
            }
        }
        .frame(height: 330)
        .padding(.horizontal, 18)
    }

    private func pinLabel(_ pin: Pin) -> some View {
        SwiftUI.Group {
            if pin.breakTitle != nil { Image(systemName: "cup.and.saucer.fill").font(.caption.bold()) }
            else if let number = pin.number { Text("\(number)").font(.caption.bold()) }
            else { Image(systemName: "mappin").font(.headline.bold()) }
        }
        .foregroundStyle(.white)
        .frame(width: 36, height: 36)
        .background(pin.breakTitle == nil ? Color.indigo : Color.teal, in: Circle())
        .overlay(Circle().strokeBorder(.white, lineWidth: 2))
        .shadow(radius: 2)
    }
}

struct MapMarkerPicker: View {
    @Environment(\.dismiss) private var dismiss
    let map: FestivalMap
    let image: CGImage
    let onConfirm: (MapMarker?) -> Void
    @State private var marker: MapMarker?

    init(map: FestivalMap, image: CGImage, marker: MapMarker?, onConfirm: @escaping (MapMarker?) -> Void) {
        self.map = map
        self.image = image
        self.onConfirm = onConfirm
        _marker = State(initialValue: marker?.mapId == map.id ? marker : nil)
    }

    var body: some View {
        SheetShell(title: "Choose location on map") {
            Screen {
                Text("Tap the map to place or move the pin.").font(.subheadline)
                FestivalMapView(image: image, pins: marker.map {
                    [.init(id: "selection", number: nil, marker: $0)]
                } ?? [], onTap: { point, layout in
                    if let position = layout.marker(at: point, mapID: map.id) { marker = position }
                })
                PrimaryButton(title: "Confirm location", enabled: marker != nil) { onConfirm(marker); dismiss() }
                if marker != nil {
                    Button("Remove map pin", role: .destructive) { onConfirm(nil); dismiss() }
                }
            }
        }
    }
}

struct MapMarkerPreview: View {
    @Environment(AppStore.self) private var store
    let festivalID: String
    let marker: MapMarker
    var breakTitle: String? = nil
    @State private var image: CGImage?
    @State private var failed = false

    var body: some View {
        SwiftUI.Group {
            if let image {
                FestivalMapView(image: image, pins: [.init(id: "preview", number: nil, marker: marker, breakTitle: breakTitle)])
            } else if failed {
                Text("This pin’s map image is unavailable.").font(.caption).foregroundStyle(.secondary)
            } else {
                ProgressView("Loading pin")
            }
        }.task(id: marker.mapId) {
            image = nil
            failed = false
            do {
                image = try await store.festivalMap(festivalID: festivalID, revision: marker.mapId)?.decodedImage()
                failed = image == nil
            } catch is CancellationError {
                return
            } catch {
                failed = true
            }
        }
    }
}

struct FestivalMapSelectionSection: View {
    @Binding var upload: MapImageUpload?
    @Binding var loading: Bool
    @State private var selection: PhotosPickerItem?
    @State private var error: String?

    var body: some View {
        let pickerTitle = upload == nil ? "Select map image" : "Choose a different image"
        Section("Festival Map") {
            if let upload {
                Image(upload.image, scale: 1, label: Text("Selected map preview")).resizable().scaledToFit().frame(maxHeight: 150)
            }
            PhotosPicker(selection: $selection, matching: .images, preferredItemEncoding: .current) {
                Label(pickerTitle, systemImage: "photo")
            }
            if loading { ProgressView("Reading map image") }
            if upload != nil || loading {
                Button("Remove selected image", role: .destructive) {
                    selection = nil
                    upload = nil
                    loading = false
                    error = nil
                }
            }
            if let error { Text(error).font(.footnote).foregroundStyle(.red) }
            Text("JPEG or PNG · up to 5 MB and 4096 × 4096 pixels").font(.caption).foregroundStyle(.secondary)
        }
        .onChange(of: selection) { _, item in loading = item != nil }
        .task(id: selection) { @MainActor in
            guard let selection else { return }
            error = nil
            do {
                guard let data = try await selection.loadTransferable(type: Data.self) else {
                    throw APIError(code: "map_photo", message: "The selected photo could not be read.")
                }
                let selected = try MapImageUpload(data)
                try Task.checkCancellation()
                upload = selected
            } catch is CancellationError {
                return
            } catch {
                guard !Task.isCancelled else { return }
                self.error = error.localizedDescription
            }
            loading = false
        }
    }
}

struct FestivalMapManagementView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let festival: Festival
    @State private var upload: MapImageUpload?
    @State private var loading = false
    @State private var current: CGImage?
    @State private var failure: String?
    @State private var checking = true
    @State private var uploading = false
    @State private var location: FestivalLocationDraft

    init(festival: Festival) {
        self.festival = festival
        _location = State(initialValue: FestivalLocationDraft(original: festival.location))
    }

    var body: some View {
        SheetShell(title: "Manage festival") {
            Form {
                if let user = store.user, festival.createdBy == user.id {
                    Section("Festival location") {
                        CityLocationPicker(draft: $location)
                        Button("Save location") {
                            Task {
                                if await store.perform({ try await store.updateFestivalLocation(location, for: festival) }) {
                                    dismiss()
                                }
                            }
                        }.disabled(!location.edited || !store.writable || uploading)
                    }
                }
                Section(festival.name) {
                    if checking { ProgressView("Loading current map") }
                    else if let current {
                        Image(decorative: current, scale: 1).resizable().scaledToFit().frame(maxHeight: 150)
                            .accessibilityLabel("Current festival map")
                        Text("Existing pins stay on the image where they were placed. New pins use the replacement map.")
                    } else if let failure { Text(failure).foregroundStyle(.secondary) }
                    else { Text("No festival map uploaded.") }
                }
                FestivalMapSelectionSection(upload: $upload, loading: $loading).disabled(uploading)
                if festival.createdBy == store.user?.id {
                    Button("Upload map") {
                        guard let upload else { return }
                        Task {
                            guard !uploading else { return }
                            uploading = true
                            defer { uploading = false }
                            failure = nil
                            do {
                                try await store.uploadFestivalMap(festivalID: festival.id, upload: upload)
                                dismiss()
                                store.notice = "Festival map uploaded."
                            } catch {
                                failure = error.localizedDescription
                            }
                        }
                    }.disabled(upload == nil || loading || uploading || !store.writable)
                }
                if let failure, current != nil { Text(failure).font(.footnote).foregroundStyle(.red) }
            }
            .task {
                do { current = try await store.festivalMap(festivalID: festival.id)?.decodedImage() }
                catch { failure = error.localizedDescription }
                checking = false
            }
        }
    }
}
