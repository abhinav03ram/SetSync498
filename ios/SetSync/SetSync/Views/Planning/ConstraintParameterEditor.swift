import SwiftUI

struct ConstraintParameterEditor: View {
    @Environment(AppStore.self) private var store
    @Binding var parameters: String
    private var object: [String: Any] { (try? JSONSerialization.jsonObject(with: Data(parameters.utf8))) as? [String: Any] ?? [:] }
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            ForEach(object.keys.sorted(), id: \.self) { key in
                let value = object[key]
                if let string = value as? String, FestivalClock.date(string) != nil {
                    DatePicker(label(key), selection: Binding(get: { FestivalClock.date(object[key] as? String ?? "") ?? Date() }, set: { set(key, FestivalClock.iso($0)) }))
                } else if key == "artist_id" {
                    Picker("Artist", selection: stringBinding(key)) { ForEach(Array(Set(store.performances.map(\.artistId))).sorted(), id: \.self) { Text(store.artist($0)).tag($0) } }
                } else if key == "stage_id" {
                    Picker("Stage", selection: stringBinding(key)) { ForEach(Array(Set(store.performances.map(\.stageId))).sorted(), id: \.self) { Text(store.stage($0)).tag($0) } }
                } else if value is NSNumber {
                    HStack { Text(label(key)); Spacer(); TextField(label(key), value: Binding(get: { (object[key] as? NSNumber)?.intValue ?? 0 }, set: { set(key, $0) }), format: .number).keyboardType(.numberPad).multilineTextAlignment(.trailing).frame(maxWidth: 100) }
                } else if value is String {
                    VStack(alignment: .leading, spacing: 4) { Text(label(key)).font(.caption).foregroundStyle(.secondary); TextField(label(key), text: stringBinding(key)).textFieldStyle(.roundedBorder) }
                }
            }
            if object.isEmpty { Text("No additional fields.").font(.caption).foregroundStyle(.secondary) }
        }.environment(\.timeZone, FestivalClock.zone)
    }
    private func label(_ key: String) -> String {
        switch key { case "start", "start_time": "No earlier than"; case "end", "end_time": "No later than"; case "duration_minutes": "Duration (minutes)"; case "max_minutes": "Maximum walk (minutes)"; default: key.replacingOccurrences(of: "_", with: " ").capitalized }
    }
    private func stringBinding(_ key: String) -> Binding<String> { Binding(get: { object[key] as? String ?? "" }, set: { set(key, $0) }) }
    private func set(_ key: String, _ value: Any) {
        var updated = object; updated[key] = value
        if let data = try? JSONSerialization.data(withJSONObject: updated, options: [.sortedKeys]), let string = String(data: data, encoding: .utf8) { parameters = string }
    }
}
struct ConstraintSummary: View {
    @Environment(AppStore.self) private var store
    let parameters: String
    private var object: [String: Any] { (try? JSONSerialization.jsonObject(with: Data(parameters.utf8))) as? [String: Any] ?? [:] }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(object.keys.sorted(), id: \.self) { key in
                if let value = object[key], !(value is NSNull) {
                    HStack(alignment: .top) { Text(key.replacingOccurrences(of: "_", with: " ").capitalized).foregroundStyle(.secondary); Spacer(); Text(display(value, key: key)).multilineTextAlignment(.trailing) }.font(.subheadline)
                }
            }
        }
    }
    private func display(_ value: Any, key: String) -> String {
        let string = String(describing: value)
        if key == "artist_id" { return store.artist(string) }
        if key == "stage_id" { return store.stage(string) }
        if FestivalClock.date(string) != nil { return FestivalClock.day(string) + " · " + FestivalClock.time(string) }
        return string
    }
}
