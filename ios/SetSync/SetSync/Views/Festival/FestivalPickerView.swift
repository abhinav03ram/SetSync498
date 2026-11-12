import SwiftUI
struct FestivalPickerView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @Binding var selection: String
    @State private var search = ""
    @State private var create = false
    private var matches: [Festival] { store.festivals.filter { search.isEmpty || "\($0.name) \($0.location ?? "") \($0.startDate ?? "")".localizedCaseInsensitiveContains(search) } }
    var body: some View {
        List {
            ForEach(matches) { festival in
                Button { selection = festival.id; dismiss() } label: {
                    HStack { VStack(alignment: .leading, spacing: 4) { Text(festival.name).font(.headline); Text(festival.location ?? "Festival").font(.caption).foregroundStyle(.secondary) }; Spacer(); if selection == festival.id { Image(systemName: "checkmark") } }
                }.foregroundStyle(.primary)
            }
            if matches.isEmpty { Text("No festivals found").foregroundStyle(.secondary) }
            Button { create = true } label: { Label("Add a festival", systemImage: "plus") }.disabled(!store.writable)
        }.navigationTitle("Choose a festival").navigationBarTitleDisplayMode(.inline)
            .searchable(text: $search, prompt: "Name, place, or date")
            .sheet(isPresented: $create) { FestivalCreateView(selection: $selection) }
    }
}
struct FestivalCreateView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @Binding var selection: String
    @State private var name = ""
    @State private var location = ""
    @State private var start = Date()
    @State private var end = Date()
    @State private var timezone = TimeZone.current.identifier
    private var zone: TimeZone { TimeZone(identifier: timezone) ?? .current }
    private func dateOnly(_ date: Date) -> String { let f = DateFormatter(); f.timeZone = zone; f.dateFormat = "yyyy-MM-dd"; return f.string(from: date) }
    var body: some View {
        SheetShell(title: "Add festival") {
            Form {
                Section("Festival") { TextField("Festival name", text: $name); TextField("Location", text: $location) }
                Section("Dates") { DatePicker("Starts", selection: $start, displayedComponents: .date); DatePicker("Ends", selection: $end, in: start..., displayedComponents: .date) }
                Section { Picker("Time zone", selection: $timezone) { ForEach(TimeZone.knownTimeZoneIdentifiers, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ")).tag($0) } }.pickerStyle(.navigationLink) } footer: { Text("Where the festival takes place. Times like \"6 pm\" are read in this zone.") }
                Section { PrimaryButton(title: "Save festival", enabled: store.writable && name.nonempty != nil && end >= start) {
                    Task {
                        if await store.perform({ let festival: Festival = try await store.repository.execute(try .write("festivals", FestivalCreateRequest(name: name.trimmingCharacters(in: .whitespacesAndNewlines), location: location.nonempty, startDate: dateOnly(start), endDate: dateOnly(end), timezone: timezone))); store.festivals.append(festival); selection = festival.id }) { dismiss() }
                    }
                } }
            }.environment(\.timeZone, zone)
        }
    }
}
