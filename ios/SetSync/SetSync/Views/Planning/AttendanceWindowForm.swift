import SwiftUI

struct AttendanceWindow {
    let officialStart: Date
    let officialEnd: Date
    private let officialStartText: String
    private let officialEndText: String
    var arrival: Date
    var departure: Date

    init?(performance: Performance, planned: ScheduleItem? = nil) {
        guard let start = FestivalClock.date(performance.startTime),
              let end = FestivalClock.date(performance.endTime), start < end else { return nil }
        officialStart = start
        officialEnd = end
        officialStartText = performance.startTime
        officialEndText = performance.endTime
        arrival = planned.flatMap { FestivalClock.date($0.startTime) } ?? start
        departure = planned.flatMap { FestivalClock.date($0.endTime) } ?? end
        if times == nil { reset() }
    }

    var times: (start: String, end: String)? {
        guard officialStart <= arrival, arrival < departure, departure <= officialEnd else { return nil }
        return (arrival == officialStart ? officialStartText : timestamp(arrival),
                departure == officialEnd ? officialEndText : timestamp(departure))
    }

    var isPartial: Bool { officialStart < arrival || departure < officialEnd }

    mutating func reset() {
        arrival = officialStart
        departure = officialEnd
    }

    private func timestamp(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.string(from: date)
    }
}

struct AttendanceWindowForm: View {
    let performance: Performance
    let buttonTitle: String
    let timingWarnings: (String, String) -> [String]
    let canStage: (String, String) -> Bool
    let onConfirm: (String, String) -> Void
    @State private var window: AttendanceWindow?

    init(performance: Performance, planned: ScheduleItem? = nil, buttonTitle: String,
         canStage: @escaping (String, String) -> Bool = { _, _ in true },
         timingWarnings: @escaping (String, String) -> [String] = { _, _ in [] },
         onConfirm: @escaping (String, String) -> Void) {
        self.performance = performance
        self.buttonTitle = buttonTitle
        self.canStage = canStage
        self.timingWarnings = timingWarnings
        self.onConfirm = onConfirm
        _window = State(initialValue: AttendanceWindow(performance: performance, planned: planned))
    }

    var body: some View {
        Card {
            Text("Full set · " + FestivalClock.range(performance.startTime, performance.endTime))
                .font(.subheadline).foregroundStyle(.secondary)
            if let window {
                let bounds = window.officialStart...window.officialEnd
                let showsDate = FestivalClock.dayKey(performance.startTime) != FestivalClock.dayKey(performance.endTime)
                let components: DatePickerComponents = showsDate ? [.date, .hourAndMinute] : .hourAndMinute
                DatePicker("Planned arrival", selection: time(\.arrival), in: bounds, displayedComponents: components)
                DatePicker("Planned departure", selection: time(\.departure), in: bounds, displayedComponents: components)
                if let times = window.times {
                    let elapsed = window.departure.timeIntervalSince(window.arrival)
                    let duration = Duration.seconds(elapsed).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .abbreviated))
                    Text(window.isPartial ? "Partial attendance · \(duration)" : "Full attendance · \(duration)")
                        .font(.caption).foregroundStyle(.secondary)
                    if !canStage(times.start, times.end) {
                        Text("Choose attendance that overlaps the original event.").font(.caption).foregroundStyle(.secondary)
                    }
                    let warnings = timingWarnings(times.start, times.end)
                    ForEach(warnings, id: \.self) { warning in
                        Label(warning, systemImage: "exclamationmark.triangle").font(.caption)
                    }
                } else {
                    Text("Departure must follow arrival within the full set.").font(.caption).foregroundStyle(.secondary)
                }
                Button("Reset to Full Performance") { self.window?.reset() }
                    .disabled(!window.isPartial && window.times != nil)
                Button(buttonTitle) {
                    guard let times = self.window?.times, canStage(times.start, times.end) else { return }
                    onConfirm(times.start, times.end)
                }.disabled(window.times.map { !canStage($0.start, $0.end) } ?? true)
            } else {
                Text("This performance has no valid time range.").foregroundStyle(.secondary)
            }
        }.environment(\.timeZone, FestivalClock.zone)
    }

    private func time(_ keyPath: WritableKeyPath<AttendanceWindow, Date>) -> Binding<Date> {
        Binding(get: { window?[keyPath: keyPath] ?? .distantPast },
                set: { window?[keyPath: keyPath] = $0 })
    }
}
