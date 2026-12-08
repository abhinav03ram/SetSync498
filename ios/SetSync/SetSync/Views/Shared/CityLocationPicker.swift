import SwiftUI

struct CityLocationPicker: View {
    @Binding var draft: FestivalLocationDraft
    @FocusState private var focused: Bool
    @State private var suggestions: [USCity] = []
    @State private var resultsQuery = ""
    @State private var unavailable = false

    private var query: String { focused && draft.selection == nil ? draft.text : "" }

    var body: some View {
        HStack {
            TextField("Search city or state", text: Binding(get: { draft.text }, set: { draft.type($0) }))
                .focused($focused)
                .accessibilityLabel("Festival location")
                .accessibilityIdentifier("festival.location.search")
            if !draft.text.isEmpty {
                Button {
                    draft.type("")
                    focused = true
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                }
                .buttonStyle(.borderless)
                .accessibilityLabel("Clear location")
            }
        }
        .task(id: query) { await search(query) }
        if query.nonempty != nil {
            if unavailable {
                Text("The bundled city list couldn’t be opened.").font(.footnote).foregroundStyle(.secondary)
            } else if resultsQuery == query {
                if suggestions.isEmpty {
                    Text("No places match. Try a city or state.").font(.footnote).foregroundStyle(.secondary)
                }
                ForEach(suggestions) { place in
                    Button {
                        draft.select(place)
                        focused = false
                    } label: {
                        VStack(alignment: .leading) {
                            Text(place.location)
                            Text(place.stateName).font(.caption).foregroundStyle(.secondary)
                        }
                    }.buttonStyle(.borderless)
                }
            }
        }
    }

    private func search(_ query: String) async {
        guard query.nonempty != nil else { return }
        do {
            let index = try await USCitySearch.bundled.value
            let matches = await Task.detached(priority: .userInitiated) { index.suggestions(for: query) }.value
            guard !Task.isCancelled else { return }
            suggestions = matches
            resultsQuery = query
        } catch {
            guard !Task.isCancelled else { return }
            unavailable = true
        }
    }
}
