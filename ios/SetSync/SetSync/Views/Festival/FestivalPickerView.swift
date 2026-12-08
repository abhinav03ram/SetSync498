import SwiftUI
struct FestivalPickerView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @Binding var selection: String
    @State private var search = ""
    @State private var create = false
    @State private var managingMap: Festival?
    private var matches: [Festival] { store.festivals.filter { search.isEmpty || "\($0.name) \($0.location ?? "") \($0.startDate ?? "")".localizedCaseInsensitiveContains(search) } }
    var body: some View {
        List {
            ForEach(matches) { festival in
                Button { selection = festival.id; dismiss() } label: {
                    HStack { VStack(alignment: .leading, spacing: 4) { Text(festival.name).font(.headline); Text(festival.location ?? "Festival").font(.caption).foregroundStyle(.secondary) }; Spacer(); if selection == festival.id { Image(systemName: "checkmark") } }
                }.foregroundStyle(.primary)
                    .swipeActions {
                        if festival.createdBy == store.user?.id, !store.offline {
                            Button("Manage festival", systemImage: "gearshape") { managingMap = festival }.tint(.indigo)
                        }
                    }
                    .contextMenu {
                        if festival.createdBy == store.user?.id, !store.offline {
                            Button("Manage festival", systemImage: "gearshape") { managingMap = festival }
                        }
                    }
            }
            if matches.isEmpty { Text("No festivals found").foregroundStyle(.secondary) }
            Button { create = true } label: { Label("Add a festival", systemImage: "plus") }.disabled(!store.writable)
        }.navigationTitle("Choose a festival").navigationBarTitleDisplayMode(.inline)
            .searchable(text: $search, prompt: "Name, place, or date")
            .sheet(isPresented: $create) { FestivalCreateView(selection: $selection) }
            .sheet(item: $managingMap) { FestivalMapManagementView(festival: $0) }
    }
}
struct FestivalCreateView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @Binding var selection: String
    @State private var name = ""
    @State private var upload: MapImageUpload?
    @State private var loadingMap = false
    @State private var created: Festival?
    @State private var failure: String?
    @State private var location = FestivalLocationDraft()
    @State private var start = Date()
    @State private var end = Date()
    @State private var timezone = TimeZone.current.identifier
    private var zone: TimeZone { TimeZone(identifier: timezone) ?? .current }
    private func dateOnly(_ date: Date) -> String { let f = DateFormatter(); f.timeZone = zone; f.dateFormat = "yyyy-MM-dd"; return f.string(from: date) }
    var body: some View {
        SheetShell(title: "Add festival") {
            Form {
                SwiftUI.Group {
                    Section("Festival") {
                        TextField("Festival name", text: $name)
                        CityLocationPicker(draft: $location)
                    }
                    Section("Dates") { DatePicker("Starts", selection: $start, displayedComponents: .date); DatePicker("Ends", selection: $end, in: start..., displayedComponents: .date) }
                    Section { Picker("Time zone", selection: $timezone) { ForEach(TimeZone.knownTimeZoneIdentifiers, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")).tag($0) } }.pickerStyle(.navigationLink) } footer: { Text("Where the festival takes place. Times like \"6 pm\" are read in this zone.") }
                }.disabled(created != nil || store.busy)
                FestivalMapSelectionSection(upload: $upload, loading: $loadingMap).disabled(store.busy)
                Section {
                    if let failure { Text(failure).foregroundStyle(.red) }
                    if created != nil {
                        PrimaryButton(title: "Retry map upload", enabled: store.writable && upload != nil && !loadingMap) {
                            Task { await save() }
                        }
                        Button("Done for now") { dismiss() }
                    } else {
                        PrimaryButton(title: "Save festival", enabled: store.writable && !loadingMap && name.nonempty != nil && end >= start) {
                            Task { await save() }
                        }
                    }
                }
            }.environment(\.timeZone, zone)
        }
    }

    private func save() async {
        failure = nil
        let success = await store.perform {
            let festival: Festival
            if let created {
                festival = created
            } else {
                let request = FestivalCreateRequest(name: name.trimmingCharacters(in: .whitespacesAndNewlines),
                                                    location: try location.selectedLocation(), startDate: dateOnly(start),
                                                    endDate: dateOnly(end), timezone: timezone)
                festival = try await store.repository.execute(try .write("festivals", request))
                store.festivals.append(festival)
                selection = festival.id
                created = festival
            }
            if let upload {
                try await store.uploadFestivalMap(festivalID: festival.id, upload: upload)
                store.notice = "Festival and map saved."
            }
        }
        if success {
            dismiss()
        } else if let error = store.errorMessage {
            failure = created == nil ? error : "Festival created, but its map upload failed. Retry here or use Manage festival later. " + error
            store.errorMessage = nil
        }
    }

}
