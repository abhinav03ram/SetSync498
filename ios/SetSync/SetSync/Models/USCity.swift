import Foundation

struct USCity: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let city: String
    let state: String

    var location: String { "\(city), \(state)" }
    var stateName: String { Self.states[state] ?? state }

    static let states = [
        "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
        "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
        "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
        "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
        "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine",
        "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
        "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
        "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
        "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
        "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
        "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
        "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
        "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"
    ]
}

struct USCitySearch: Sendable {
    private struct Entry: Sendable {
        let place: USCity
        let name: String
    }

    private let entries: [Entry]
    private let byState: [String: [Entry]]
    private static let aliases = USCity.states.flatMap { code, name in
        [(term: code.lowercased(), state: code), (term: normalize(name), state: code)]
    }.sorted { $0.term.count > $1.term.count }

    static let bundled = Task.detached(priority: .userInitiated) {
        try USCitySearch(places: loadPlaces())
    }

    init(places: [USCity]) {
        let sorted = places.map { Entry(place: $0, name: Self.normalize($0.city)) }.sorted {
            ($0.name, $0.place.state, $0.place.id) < ($1.name, $1.place.state, $1.place.id)
        }
        entries = sorted
        byState = Dictionary(grouping: sorted) { $0.place.state }
    }

    static func loadPlaces(bundle: Bundle = .main) throws -> [USCity] {
        guard let url = bundle.url(forResource: "us_cities", withExtension: "json") else {
            throw CocoaError(.fileNoSuchFile)
        }
        let places = try JSONDecoder().decode([USCity].self, from: Data(contentsOf: url))
        guard Set(places.map(\.state)) == Set(USCity.states.keys),
              Set(places.map(\.id)).count == places.count,
              places.allSatisfy({ !$0.city.isEmpty && !$0.id.isEmpty }) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        return places
    }

    func suggestions(for query: String) -> [USCity] {
        let query = Self.normalize(query)
        guard !query.isEmpty else { return [] }

        if let state = Self.aliases.first(where: { $0.term == query })?.state {
            let candidates = query.count == 2 ? byState[state] ?? [] : entries
            return ranked(candidates, city: query, states: [state], stateQuery: true)
        }

        // Try the longest state suffix first, so West Virginia takes precedence over Virginia.
        for alias in Self.aliases where query.hasSuffix(" " + alias.term) {
            let city = String(query.dropLast(alias.term.count + 1))
            let matches = ranked(byState[alias.state] ?? [], city: city, states: [])
            if !matches.isEmpty { return matches }
        }

        let states = Set(Self.aliases.filter {
            $0.term == query || (query.count >= 2 && $0.term.hasPrefix(query) && $0.term.count > 2)
        }.map(\.state))
        return ranked(entries, city: query, states: states)
    }

    private func ranked(_ candidates: [Entry], city: String, states: Set<String>, stateQuery: Bool = false) -> [USCity] {
        let limit = 7
        var buckets = Array(repeating: [USCity](), count: 4)
        for entry in candidates {
            let rank: Int
            if entry.name == city { rank = 0 }
            else if !stateQuery && entry.name.hasPrefix(city) { rank = 1 }
            else if !stateQuery && entry.name.contains(city) { rank = 2 }
            else if states.contains(entry.place.state) { rank = 3 }
            else { continue }
            if buckets[rank].count < limit { buckets[rank].append(entry.place) }
            if buckets[0].count == limit { break }
        }
        return Array(buckets.joined().prefix(limit))
    }

    private static func normalize(_ string: String) -> String {
        string.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: Locale(identifier: "en_US_POSIX"))
            .split { $0.isWhitespace || $0 == "," }.joined(separator: " ")
    }
}

struct FestivalLocationDraft {
    let original: String?
    private(set) var text: String
    private(set) var selection: USCity?
    private(set) var edited = false

    init(original: String? = nil) {
        self.original = original
        text = original ?? ""
    }

    mutating func type(_ newText: String) {
        guard text != newText else { return }
        text = newText
        selection = nil
        edited = true
    }

    mutating func select(_ place: USCity) {
        selection = place
        text = place.location
        edited = true
    }

    func selectedLocation() throws -> String {
        guard let selection else {
            throw APIError(code: "festival_location", message: "Select a city and state from the suggestions.")
        }
        return selection.location
    }

    func locationForEdit() throws -> String? {
        if edited { return try selectedLocation() }
        return original
    }
}
