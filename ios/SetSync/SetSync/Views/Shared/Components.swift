import SwiftUI

enum SetSyncStyle {
    static let canvas = Color(uiColor: .systemGroupedBackground)
    static let ink = Color.primary
    static let accent = Color(red: 0.13, green: 0.29, blue: 0.23)
}
struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 14) { content }
            .frame(maxWidth: .infinity, alignment: .leading).padding(18)
            .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18))
            .overlay(RoundedRectangle(cornerRadius: 18).strokeBorder(.primary.opacity(0.08)))
    }
}
struct Eyebrow: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text.uppercased()).font(.caption.weight(.semibold)).tracking(1).foregroundStyle(.secondary) }
}
struct PrimaryButton: View {
    let title: String
    var symbol: String? = nil
    var enabled = true
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) { if let symbol { Image(systemName: symbol) }; Text(title).fontWeight(.semibold) }
                .frame(maxWidth: .infinity).padding(.vertical, 13)
        }
        .buttonStyle(.borderedProminent).tint(SetSyncStyle.accent).disabled(!enabled)
        .accessibilityIdentifier(title)
    }
}
struct ActionRow: View {
    let title: String
    var subtitle: String? = nil
    var symbol = "chevron.right"
    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 4) { Text(title).font(.body.weight(.semibold)); if let subtitle { Text(subtitle).font(.subheadline).foregroundStyle(.secondary) } }
            Spacer(minLength: 8); Image(systemName: symbol).font(.footnote.weight(.semibold)).foregroundStyle(.secondary)
        }.frame(minHeight: 36).contentShape(Rectangle())
    }
}
struct EmptyState: View {
    let symbol: String
    let title: String
    let message: String
    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: symbol).font(.system(size: 34, weight: .light)).foregroundStyle(SetSyncStyle.accent).padding(22).background(SetSyncStyle.accent.opacity(0.08), in: Circle())
            Text(title).font(.title2.bold())
            Text(message).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }.frame(maxWidth: .infinity).padding(.vertical, 24)
    }
}
struct StatusBanner: View {
    let title: String
    let message: String
    var symbol = "info.circle"
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: symbol).padding(.top, 2)
            VStack(alignment: .leading, spacing: 4) { Text(title).font(.subheadline.bold()); Text(message).font(.caption).foregroundStyle(.secondary) }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).background(.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 12))
    }
}
struct FestivalHeader: View {
    @Environment(AppStore.self) private var store
    var body: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 4) {
                Text(store.group?.name ?? "Your festival, together").font(.headline)
                Text(store.festival?.name ?? "Choose a festival to get started").font(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            Text(store.offline ? "Saved copy" : store.isDemo ? "Demo" : "Live")
                .font(.caption.weight(.medium)).padding(.horizontal, 10).padding(.vertical, 6).background(.primary.opacity(0.06), in: Capsule())
        }
    }
}
struct Screen<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        ScrollView { VStack(alignment: .leading, spacing: 20) { content }.padding(20).frame(maxWidth: 680).frame(maxWidth: .infinity) }
            .background(SetSyncStyle.canvas)
    }
}
struct SheetShell<Content: View>: View {
    @Environment(AppStore.self) private var store
    @State private var sheetID = UUID()
    let title: String
    @ViewBuilder var content: Content
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            content.navigationTitle(title).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        }.tint(SetSyncStyle.accent)
        .onAppear { if !store.sheetIDs.contains(sheetID) { store.sheetIDs.append(sheetID) } }
        .onDisappear { store.sheetIDs.removeAll { $0 == sheetID } }
        .overlay(alignment: .top) { if store.busy { ProgressView().padding(12).background(.regularMaterial, in: Capsule()) } }
        .alert("Couldn’t complete the request", isPresented: Binding(get: { store.errorMessage != nil && store.sheetIDs.last == sheetID }, set: { if !$0 { store.errorMessage = nil } })) {
            Button("OK") { store.errorMessage = nil }
        } message: { Text(store.errorMessage ?? "Please try again.") }
    }
}
struct PriorityPicker: View {
    let selected: Priority?
    let action: (Priority) -> Void
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack { ForEach(Priority.allCases) { p in choice(p) } }
            VStack { ForEach(Priority.allCases) { p in choice(p) } }
        }
    }
    private func choice(_ p: Priority) -> some View {
        Button { action(p) } label: {
            Label(p.title, systemImage: p.symbol).font(.subheadline.weight(.medium)).frame(maxWidth: .infinity).padding(.vertical, 10)
                .foregroundStyle(selected == p ? Color.white : Color.primary)
                .background(selected == p ? SetSyncStyle.accent : Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
        }.buttonStyle(.plain).accessibilityAddTraits(selected == p ? .isSelected : [])
    }
}
/// A member's initials in a colored circle. Tap (or hover with a pointer) to see their name.
struct AttendeeAvatar: View {
    @Environment(AppStore.self) private var store
    let userID: String
    var size: CGFloat = 26
    @State private var showingName = false
    private static let palette: [Color] = [.blue, .orange, .purple, .pink, .teal, .indigo, .brown, .mint]
    private var color: Color { Self.palette[userID.unicodeScalars.reduce(0) { $0 &+ Int($1.value) } % Self.palette.count] }
    var body: some View {
        Text(store.initials(userID))
            .font(.system(size: size * 0.4, weight: .semibold)).minimumScaleFactor(0.6)
            .foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(color, in: Circle())
            .overlay(Circle().strokeBorder(Color(uiColor: .secondarySystemGroupedBackground), lineWidth: 1.5))
            .contentShape(Circle())
            // High priority so tapping an avatar inside a tappable card shows the name instead.
            .highPriorityGesture(TapGesture().onEnded { showingName = true })
            .help(store.attendeeName(userID))
            .popover(isPresented: $showingName) {
                Text(store.attendeeName(userID)).font(.subheadline.weight(.medium)).padding(.horizontal, 12).padding(.vertical, 8)
                    .presentationCompactAdaptation(.popover)
            }
            .accessibilityElement().accessibilityLabel(store.attendeeName(userID))
    }
}

/// Overlapping avatars for everyone at an entry; past `limit` the rest collapse to "+n".
struct AttendeeAvatars: View {
    let userIDs: [String]
    var size: CGFloat = 26
    var limit = 5
    var body: some View {
        HStack(spacing: -size * 0.25) {
            ForEach(userIDs.prefix(limit), id: \.self) { AttendeeAvatar(userID: $0, size: size) }
            if userIDs.count > limit {
                Text("+\(userIDs.count - limit)").font(.system(size: size * 0.38, weight: .semibold))
                    .frame(width: size, height: size).background(.quaternary, in: Circle())
            }
        }
        .accessibilityElement(children: .contain)
    }
}

struct AgendaRow: View {
    @Environment(AppStore.self) private var store
    let item: ScheduleItem
    /// Off in a personal plan, where every entry is the viewer's own.
    var showsAttendees = true
    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(alignment: .trailing, spacing: 4) { Text(FestivalClock.time(item.startTime)).font(.caption.weight(.semibold)); Text(FestivalClock.time(item.endTime)).font(.caption).foregroundStyle(.secondary) }.frame(width: 73, alignment: .trailing)
            RoundedRectangle(cornerRadius: 2).fill(item.itemType == "break" ? Color.secondary.opacity(0.4) : SetSyncStyle.accent).frame(width: 3)
            VStack(alignment: .leading, spacing: 5) {
                Label(store.title(item), systemImage: item.itemType == "break" ? "cup.and.saucer" : "music.note").font(.headline)
                if let subtitle = store.subtitle(item).nonempty { Text(subtitle).font(.subheadline).foregroundStyle(.secondary) }
                if showsAttendees { AttendeeAvatars(userIDs: store.attendees(item), size: 24) }
                if let performance = store.performance(item),
                   let note = item.attendanceNote(for: performance) {
                    Text("Partial attendance · " + note).font(.caption).foregroundStyle(.secondary)
                    Text("Full set · " + FestivalClock.range(performance.startTime, performance.endTime))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
        }.fixedSize(horizontal: false, vertical: true).padding(.vertical, 5)
    }
}

struct PreferenceAppliedPopup: View {
    @Environment(AppStore.self) private var store
    let confirmation: PreferenceConfirmation
    private var message: String { "\(store.artist(confirmation.artistID)) is now \(confirmation.current?.title ?? "Unrated")" }
    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: "checkmark.circle.fill").font(.title2).foregroundStyle(.green)
            VStack(alignment: .leading, spacing: 3) { Text("Change applied").font(.subheadline.bold()); Text(message).font(.caption).foregroundStyle(.secondary) }
            Spacer(minLength: 4)
            Button("Undo") { Task { await store.perform { try await store.undoPreference(confirmation) } } }.font(.subheadline.weight(.semibold)).underline().disabled(!store.writable)
            Button { store.preferenceConfirmation = nil } label: { Image(systemName: "xmark").font(.caption) }.accessibilityLabel("Dismiss preference confirmation")
        }
        .padding(14).background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(.green, lineWidth: 1))
        .shadow(color: .black.opacity(0.12), radius: 6, y: 3)
        .accessibilityElement(children: .contain).accessibilityIdentifier("preference.changeApplied")
        .onAppear { UIAccessibility.post(notification: .announcement, argument: "Change applied. " + message) }
    }
}

struct AttendanceAction: View {
    let title: String
    let symbol: String
    let tint: Color
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            HStack(spacing: 12) {
                Image(systemName: symbol).font(.title3).foregroundStyle(tint)
                Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(.primary)
                Spacer(); Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary)
            }.padding(14).frame(minHeight: 48)
                .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(tint.opacity(0.7)))
        }.buttonStyle(.plain).accessibilityIdentifier(title)
    }
}
