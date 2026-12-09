import SwiftUI

struct GroupTimelineView: View {
    @Environment(AppStore.self) private var store
    let layout: GroupCalendarLayout
    let showsAttendees: Bool
    let onSelect: (ScheduleItem) -> Void

    @ScaledMetric(relativeTo: .caption2) private var gutter: CGFloat = 52
    @ScaledMetric(relativeTo: .caption) private var minimumColumn: CGFloat = 68
    @ScaledMetric(relativeTo: .caption2) private var markerWidth: CGFloat = 78
    @ScaledMetric(relativeTo: .caption2) private var cap: CGFloat = 13
    private let gap: CGFloat = 3

    var body: some View {
        GeometryReader { geometry in
            let markerRail = markerWidth * CGFloat(layout.markerColumns)
            let available = max(0, geometry.size.width - gutter)
            let minimum = CGFloat(layout.maxEventColumns) * minimumColumn
            let eventWidth = max(minimum, available - markerRail)
            HStack(spacing: 0) {
                timeAxis
                if eventWidth + markerRail > available {
                    ScrollView(.horizontal) { grid(eventWidth: eventWidth, markerRail: markerRail) }
                        .defaultScrollAnchor(.leading)
                } else {
                    grid(eventWidth: eventWidth, markerRail: markerRail)
                }
            }
        }
        .frame(height: layout.height + cap + GroupCalendarLayout.markerHeight)
        .accessibilityIdentifier("group.calendar")
    }

    private var timeAxis: some View {
        let formatter = DateFormatter()
        formatter.timeZone = FestivalClock.zone
        formatter.setLocalizedDateFormatFromTemplate("h a")
        return ZStack(alignment: .topTrailing) {
            ForEach(layout.hours, id: \.self) { hour in
                Text(formatter.string(from: hour))
                    .font(.caption2.weight(.medium))
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .fixedSize()
                    .frame(height: cap * 2)
                    .padding(.trailing, 7)
                    .offset(y: layout.offset(hour))
            }
        }
        .frame(width: gutter, height: layout.height + cap + GroupCalendarLayout.markerHeight, alignment: .topTrailing)
        .accessibilityHidden(true)
    }

    private func eventLabel(_ item: ScheduleItem) -> String {
        var parts = [store.title(item), FestivalClock.range(item.startTime, item.endTime)]
        if showsAttendees {
            parts += GroupCalendarLayout.attendees(for: item)?.map(store.attendeeName) ?? ["Attendance unavailable"]
        }
        return parts.joined(separator: ", ")
    }

    private func grid(eventWidth: CGFloat, markerRail: CGFloat) -> some View {
        let width = eventWidth + markerRail
        return ZStack(alignment: .topLeading) {
            ForEach(layout.hours, id: \.self) { hour in
                Rectangle().fill(.secondary.opacity(0.24)).frame(width: width, height: 1)
                    .offset(y: cap + layout.offset(hour))
                if hour < layout.end {
                    Rectangle().fill(.secondary.opacity(0.11)).frame(width: width, height: 1)
                        .offset(y: cap + layout.offset(hour) + GroupCalendarLayout.pointsPerHour / 2)
                }
            }
            .accessibilityHidden(true)
            .allowsHitTesting(false)

            ForEach(layout.events) { event in
                let columnWidth = eventWidth / CGFloat(event.columns)
                Button { onSelect(event.item) } label: {
                    GroupCalendarEventBlock(item: event.item, width: columnWidth - gap, height: event.height,
                                            showsAttendees: showsAttendees)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(eventLabel(event.item)))
                .offset(x: CGFloat(event.column) * columnWidth + gap / 2, y: cap + layout.offset(event.start))
            }
            ForEach(layout.markers) { marker in
                NavigationLink { MeetupDetailView(meetupID: marker.meetup.id) } label: {
                    Label(marker.meetup.title ?? marker.meetup.location, systemImage: "mappin")
                        .font(.caption2.weight(.semibold))
                        .lineLimit(1)
                        .padding(.horizontal, 4)
                        .frame(width: markerWidth - gap, height: GroupCalendarLayout.markerHeight, alignment: .leading)
                        .background(.teal.opacity(0.17), in: RoundedRectangle(cornerRadius: 5))
                        .overlay(alignment: .topLeading) {
                            Capsule().fill(.teal).frame(width: 13, height: 2)
                        }
                }
                .buttonStyle(.plain)
                .accessibilityHint(FestivalClock.time(marker.meetup.meetupTime))
                .offset(x: eventWidth + CGFloat(marker.column) * markerWidth, y: cap + layout.offset(marker.time))
            }
            TimelineView(.everyMinute) { context in
                if context.date >= layout.start, context.date < layout.end,
                   FestivalClock.dayKey(FestivalClock.iso(context.date)) == FestivalClock.dayKey(FestivalClock.iso(layout.start)) {
                    Rectangle().fill(Color.red.opacity(0.75)).frame(width: width, height: 1)
                        .offset(y: cap + layout.offset(context.date))
                }
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
        .frame(width: width, height: layout.height + cap + GroupCalendarLayout.markerHeight, alignment: .topLeading)
    }
}

private struct GroupCalendarEventBlock: View {
    @Environment(AppStore.self) private var store
    @Environment(\.colorScheme) private var colorScheme
    @ScaledMetric(relativeTo: .caption) private var titleHeight: CGFloat = 15
    @ScaledMetric(relativeTo: .caption2) private var subtitleHeight: CGFloat = 13
    let item: ScheduleItem
    let width: CGFloat
    let height: CGFloat
    let showsAttendees: Bool

    private var tint: Color {
        if item.itemType == "break" { return .secondary }
        return colorScheme == .dark ? Color(red: 0.42, green: 0.72, blue: 0.55) : SetSyncStyle.accent
    }

    var body: some View {
        let attendees = showsAttendees ? GroupCalendarLayout.attendees(for: item) : nil
        let avatarLimit = width >= 100 ? 4 : 2
        let showsAvatars = !(attendees ?? []).isEmpty && height >= titleHeight + 25
        let title = store.title(item)
        let shape = RoundedRectangle(cornerRadius: 5)
        VStack(alignment: .leading, spacing: 2) {
            if height >= titleHeight {
                HStack(spacing: 3) {
                    Text(title).font(.caption.weight(.semibold)).lineLimit(1)
                    if item.marker != nil {
                        Image(systemName: "mappin").font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
            if height >= titleHeight + subtitleHeight + 27, let subtitle = store.subtitle(item).nonempty {
                Text(subtitle).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
            if height >= titleHeight + 2 * subtitleHeight + 30, width >= 144 {
                ViewThatFits(in: .horizontal) {
                    Text(FestivalClock.range(item.startTime, item.endTime)).fixedSize(horizontal: true, vertical: false)
                    Color.clear.frame(height: 0)
                }
                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 0)
            if showsAvatars, let attendees {
                AttendeeAvatars(userIDs: attendees, size: 16, limit: avatarLimit)
            }
        }
        .padding(.leading, 6)
        .padding(.trailing, 3)
        .padding(.vertical, height >= titleHeight + 8 ? 3 : 0)
        .frame(width: width, height: height, alignment: .topLeading)
        .background(tint.opacity(colorScheme == .dark ? 0.23 : 0.17), in: shape)
        .background(SetSyncStyle.canvas, in: shape)
        .overlay(alignment: .leading) { Rectangle().fill(tint).frame(width: 2) }
        .clipShape(shape)
        .contentShape(Rectangle())
    }
}

struct CalendarEventDetail: View {
    @Environment(AppStore.self) private var store
    let item: ScheduleItem
    let editable: ScheduleItem?
    let mode: ScheduleEditingMode
    @State private var editing = false

    var body: some View {
        SheetShell(title: store.title(item)) {
            Screen {
                if let subtitle = store.subtitle(item).nonempty {
                    Text(subtitle).font(.headline)
                }
                Text(FestivalClock.range(item.startTime, item.endTime)).foregroundStyle(.secondary)
                if mode == .group { GroupCalendarAttendance(item: item) }
                if let marker = item.marker, let festivalID = store.festival?.id, item.itemType == "break" {
                    NavigationLink {
                        BreakMapLocationView(festivalID: festivalID, marker: marker, title: store.title(item), location: item.breakLocation)
                    } label: {
                        Label("View break on map", systemImage: "mappin")
                    }
                }
                if let editable {
                    Button(mode == .group ? "Edit shared event" : "Edit my break") { editing = true }.disabled(!store.writable)
                        .sheet(isPresented: $editing) { PersonalPlanEditor(mode: mode, selectedItem: editable) }
                }
            }
        }
    }
}

struct GroupCalendarAttendance: View {
    @Environment(AppStore.self) private var store
    let item: ScheduleItem

    var body: some View {
        Card {
            Eyebrow("Attendees")
            if let attendees = GroupCalendarLayout.attendees(for: item) {
                if attendees.isEmpty { Text("No attendees").foregroundStyle(.secondary) }
                ForEach(attendees, id: \.self) { id in
                    HStack {
                        AttendeeAvatar(userID: id, size: 24).accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(store.attendeeName(id))
                            if id == store.user?.id, item.itemType == "performance",
                               let personal = store.personalItems.first(where: { $0.performanceId == item.performanceId }) {
                                Text(FestivalClock.range(personal.startTime, personal.endTime))
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            } else {
                Text("Attendance unavailable for this schedule.").foregroundStyle(.secondary)
            }
        }
    }
}
