import SwiftUI

/// Calendar-style view of a group split: overlapping entries sit side by side in lanes,
/// each placed and sized by its own start and end time, with attendee avatars on the card.
struct GroupTimelineView: View {
    @Environment(AppStore.self) private var store
    let items: [ScheduleItem]
    var onSelect: (ScheduleItem) -> Void = { _ in }

    private static let pointsPerMinute: CGFloat = 2.1
    private static let minCardHeight: CGFloat = 76
    private static let gutter: CGFloat = 44
    private static let laneGap: CGFloat = 4

    private struct Placed: Identifiable {
        let item: ScheduleItem
        let lane: Int
        let start: Date
        let end: Date
        var id: String { item.id }
    }

    private struct Layout {
        var placed: [Placed] = []
        var lanes = 1
        var start = Date()
        var height: CGFloat = 0
    }

    /// Greedy lane assignment, as calendar apps do. A card's minimum height counts as part of
    /// its span, so a short set never draws over the next one in its lane.
    private var layout: Layout {
        let timed = items.compactMap { item -> (ScheduleItem, Date, Date)? in
            guard let start = FestivalClock.date(item.startTime), let end = FestivalClock.date(item.endTime) else { return nil }
            return (item, start, end)
        }.sorted { $0.1 == $1.1 ? $0.0.id < $1.0.id : $0.1 < $1.1 }
        guard let first = timed.first?.1 else { return Layout() }
        let minSpan = TimeInterval(Self.minCardHeight / Self.pointsPerMinute * 60)
        var laneEnds: [Date] = [], placed: [Placed] = [], bottom = first
        for (item, start, end) in timed {
            let drawnEnd = max(end, start.addingTimeInterval(minSpan))
            let lane = laneEnds.firstIndex { $0 <= start } ?? laneEnds.count
            if lane == laneEnds.count { laneEnds.append(drawnEnd) } else { laneEnds[lane] = drawnEnd }
            placed.append(Placed(item: item, lane: lane, start: start, end: end))
            bottom = max(bottom, drawnEnd)
        }
        return Layout(placed: placed, lanes: max(laneEnds.count, 1), start: first,
                      height: y(bottom, from: first))
    }

    private func y(_ date: Date, from start: Date) -> CGFloat {
        CGFloat(date.timeIntervalSince(start) / 60) * Self.pointsPerMinute
    }

    var body: some View {
        let layout = layout
        VStack(alignment: .leading, spacing: 12) {
            Label("Group splits up · \(layout.lanes) places at once", systemImage: "arrow.triangle.branch")
                .font(.subheadline.weight(.semibold))
            GeometryReader { geometry in
                let laneWidth = (geometry.size.width - Self.gutter) / CGFloat(layout.lanes)
                ZStack(alignment: .topLeading) {
                    ForEach(timeLabels(layout), id: \.offset) { label in
                        Text(FestivalClock.time(label.time)).font(.caption2.weight(.medium)).foregroundStyle(.secondary)
                            .frame(width: Self.gutter - 6, alignment: .trailing)
                            .offset(y: label.offset)
                    }
                    ForEach(layout.placed) { placed in
                        card(placed, width: laneWidth - Self.laneGap,
                             height: max(y(placed.end, from: placed.start), Self.minCardHeight))
                            .offset(x: Self.gutter + CGFloat(placed.lane) * laneWidth, y: y(placed.start, from: layout.start))
                    }
                }
            }
            .frame(height: layout.height)
        }
    }

    /// One label per distinct start time, skipping any that would crowd the one above it.
    private func timeLabels(_ layout: Layout) -> [(time: String, offset: CGFloat)] {
        var labels: [(time: String, offset: CGFloat)] = []
        for placed in layout.placed {
            let offset = y(placed.start, from: layout.start)
            if let last = labels.last, offset - last.offset < 18 { continue }
            labels.append((placed.item.startTime, offset))
        }
        return labels
    }

    private func card(_ placed: Placed, width: CGFloat, height: CGFloat) -> some View {
        let item = placed.item
        let tint = item.itemType == "break" ? Color.secondary : SetSyncStyle.accent
        return VStack(alignment: .leading, spacing: 2) {
            Text(store.title(item)).font(.caption.weight(.semibold)).lineLimit(2)
            if let subtitle = store.subtitle(item).nonempty {
                Text(subtitle).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
            if width > 110 {
                Text(FestivalClock.range(item.startTime, item.endTime)).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 2)
            AttendeeAvatars(userIDs: store.attendees(item), size: 20, limit: width > 110 ? 4 : 2)
        }
        .padding(.leading, 9).padding(.trailing, 5).padding(.vertical, 6)
        .frame(width: width, height: height, alignment: .topLeading)
        .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
        .overlay(alignment: .leading) { RoundedRectangle(cornerRadius: 2).fill(tint).frame(width: 3).padding(.vertical, 6) }
        .contentShape(RoundedRectangle(cornerRadius: 10))
        .onTapGesture { onSelect(item) }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(store.title(item)), \(FestivalClock.range(item.startTime, item.endTime)), "
                            + store.attendees(item).map(store.person).joined(separator: ", "))
        .accessibilityAddTraits(.isButton)
    }
}
