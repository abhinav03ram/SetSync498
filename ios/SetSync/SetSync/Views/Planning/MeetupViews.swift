import SwiftUI
struct MeetupForm: View {
    @Environment(AppStore.self) private var store
    var existing: Meetup? = nil
    @State private var location = ""
    @State private var date = Date()
    @State private var review = false
    private let landmarks = ["Fountain — east side", "Fountain — west side", "Main Entrance", "Grove Stage — gate"]
    var body: some View {
        SheetShell(title: existing == nil ? "New meetup" : "Edit meetup") {
            Form {
                Section("Where") {
                    ForEach(landmarks, id: \.self) { place in Button { location = place } label: { HStack { Text(place); Spacer(); if location == place { Image(systemName: "checkmark") } } } }
                    TextField("Or enter a meeting point", text: $location)
                }
                Section("When · Eastern Time") { DatePicker("Meetup time", selection: $date); Text("Choose a time after your sets end, allowing time to walk. Arrival is not tracked.").font(.caption) }
                Section("Shared with your group") {
                    ForEach(store.members.filter { $0.userId != store.user?.id }, id: \.userId) { Text(store.person($0.userId)) }
                    Text("Everyone in the group can respond. Your performance attendance stays unchanged.").font(.caption)
                }
                Section { PrimaryButton(title: "Review meetup", enabled: store.writable && location.nonempty != nil) { review = true } }
            }.environment(\.timeZone, FestivalClock.zone)
                .onAppear { location = existing?.location ?? ""; date = existing.flatMap { FestivalClock.date($0.meetupTime) } ?? store.performances.first.flatMap { FestivalClock.date(String($0.startTime.prefix(10)) + "T20:00:00-05:00") } ?? Date() }
                .navigationDestination(isPresented: $review) { MeetupReviewView(existing: existing, location: location, date: date) }
        }
    }
}
struct MeetupReviewView: View {
    @Environment(AppStore.self) private var store
    let existing: Meetup?
    let location: String
    let date: Date
    @State private var shared = false
    var body: some View {
        Screen {
            StatusBanner(title: shared ? "Meetup shared" : "Group meetup · preview", message: "Your plan and the group’s performances stay the same.", symbol: "person.2")
            Card {
                Eyebrow(existing == nil ? "New meetup" : "Updated meetup")
                Text(location).font(.title2.bold())
                Text("\(FestivalClock.day(FestivalClock.iso(date))) · \(FestivalClock.time(FestivalClock.iso(date)))").font(.headline)
                Text("Shared with: " + store.members.filter { $0.userId != store.user?.id }.map { store.person($0.userId) }.joined(separator: ", ")).foregroundStyle(.secondary)
            }
            if existing != nil && !store.isDemo { StatusBanner(title: "This updates the shared meetup directly", message: "The current API has no proposal or group approval endpoint. Members can reply to the updated meetup.", symbol: "info.circle") }
            if !shared { PrimaryButton(title: existing == nil ? "Share meetup" : "Save shared meetup", enabled: store.writable) { Task { if await store.perform({ try await store.saveMeetup(existing: existing, location: location, date: date) }) { shared = true } } } }
            else { Label("Group members can now respond", systemImage: "checkmark.circle.fill").foregroundStyle(SetSyncStyle.accent) }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
    }
}
struct MeetupDetailView: View {
    @Environment(AppStore.self) private var store
    let meetupID: String
    @State private var edit = false
    private var meetup: Meetup? { store.meetups.first { $0.id == meetupID } }
    var body: some View {
        Screen {
            if let meetup {
                Text(meetup.location).font(.largeTitle.bold())
                Text("\(FestivalClock.day(meetup.meetupTime)) · \(FestivalClock.time(meetup.meetupTime))").font(.title3).foregroundStyle(.secondary)
                Card {
                    Eyebrow("Your reply")
                    Text(store.meetupReplies[meetup.id].map { "Saved reply: \($0 == "yes" ? "Going" : $0 == "no" ? "Can’t make it" : "Maybe")" } ?? "No reply sent from this session.").foregroundStyle(.secondary)
                    HStack {
                        Button("Going") { respond(meetup, "yes") }.buttonStyle(.borderedProminent)
                        Button("Maybe") { respond(meetup, "maybe") }.buttonStyle(.bordered)
                        Button("Can’t go") { respond(meetup, "no") }.buttonStyle(.bordered)
                    }.disabled(!store.writable)
                }
                Card {
                    Eyebrow("Shared with")
                    ForEach(store.members, id: \.userId) { member in HStack { Text(store.person(member.userId)); Spacer(); if member.userId == meetup.createdBy { Text("Created").font(.caption).foregroundStyle(.secondary) } } }
                    Text("The current API doesn’t return other members’ replies. Arrival is not tracked.").font(.caption).foregroundStyle(.secondary)
                }
                Card {
                    Label("Meeting point", systemImage: "mappin.and.ellipse").font(.headline)
                    Text(meetup.location).font(.title3)
                    Text("Use the festival’s official map for directions. Meet beside a recognizable landmark and allow time to walk.").font(.subheadline).foregroundStyle(.secondary)
                }
                if store.offline { StatusBanner(title: "Saved meetup", message: "Recent replies and changes may not appear in this copy.", symbol: "wifi.slash") }
                if meetup.createdBy == store.user?.id || store.isOrganizer { Button("Edit meetup") { edit = true }.disabled(!store.writable) }
            } else { EmptyState(symbol: "mappin.slash", title: "Meetup unavailable", message: "Refresh the group to get the latest meetups.") }
        }.navigationTitle("Meetup").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $edit) { if let meetup { MeetupForm(existing: meetup) } }
    }
    private func respond(_ meetup: Meetup, _ value: String) { Task { await store.perform { try await store.respond(meetup, response: value) } } }
}
/// The prototype has proposal acceptance, but the shared REST contract does not.
/// This separate, visibly labeled demo never sends an invented production request.
struct MeetupProposalView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var rejecting = false
    var body: some View {
        SheetShell(title: "Meetup proposal") {
            Screen {
                StatusBanner(title: "Demo proposal from Sam · not applied", message: "Proposal approval is a prototype-only flow until the API provides proposal endpoints.", symbol: "envelope")
                Card { Eyebrow("Current"); Text("8:00 pm · Fountain — east side").font(.headline) }
                Card { Eyebrow("Proposed by Sam"); Text("8:30 pm · Main Entrance").font(.headline); Text("Under the arch").foregroundStyle(.secondary) }
                Text("Nothing changes until you accept. Rejecting keeps the current meetup.").foregroundStyle(.secondary)
                HStack {
                    Button("Reject", role: .destructive) { rejecting = true }.buttonStyle(.bordered)
                    PrimaryButton(title: "Accept demo change", enabled: store.writable && store.isDemo) {
                        Task { if let meetup = store.meetups.first { if await store.perform({ try await store.saveMeetup(existing: meetup, location: "Main Entrance", date: FestivalClock.date(DemoFixture.timestamp("20:30"))!) }) { store.demoProposal = false; dismiss() } } }
                    }
                }
            }.confirmationDialog("Reject Sam’s demo proposal?", isPresented: $rejecting, titleVisibility: .visible) {
                Button("Reject proposal", role: .destructive) { store.demoProposalRejected = true; store.demoProposal = false; store.notice = "Demo proposal rejected. Original meetup kept."; dismiss() }
            } message: { Text("The meetup stays at the Fountain at 8:00 pm.") }
        }
    }
}

struct MeetupListView: View {
    @Environment(AppStore.self) private var store
    @State private var create = false
    var body: some View {
        Screen {
            if store.meetups.isEmpty { EmptyState(symbol: "mappin.and.ellipse", title: "Find each other between sets", message: "Share a time and place for the group to reunite.") }
            ForEach(store.meetups.sorted { FestivalClock.before($0.meetupTime, $1.meetupTime) }) { meetup in
                NavigationLink { MeetupDetailView(meetupID: meetup.id) } label: { Card { ActionRow(title: meetup.location, subtitle: "\(FestivalClock.day(meetup.meetupTime)) · \(FestivalClock.time(meetup.meetupTime))\n\(meetup.status.capitalized)") } }.buttonStyle(.plain)
            }
            PrimaryButton(title: "New meetup", symbol: "plus", enabled: store.writable) { create = true }
        }.navigationTitle("Group meetups").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $create) { MeetupForm() }
    }
}
