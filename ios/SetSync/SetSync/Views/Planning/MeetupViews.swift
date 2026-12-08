import SwiftUI
struct MeetupForm: View {
    @Environment(AppStore.self) private var store
    var existing: Meetup? = nil
    @State private var location = ""
    @State private var title = ""
    @State private var marker: MapMarker?
    @State private var initialized = false
    @State private var picking = false
    @State private var map: FestivalMap?
    @State private var mapImage: CGImage?
    @State private var mapLoading = true
    @State private var mapError: String?
    @State private var date = Date()
    @State private var review = false
    private let landmarks = ["Fountain — east side", "Fountain — west side", "Main Entrance", "Grove Stage — gate"]
    var body: some View {
        SheetShell(title: existing == nil ? "New meetup" : "Propose a change") {
            Form {
                if existing == nil { Section("Meetup") { TextField("Title (optional)", text: $title) } }
                Section("Where") {
                    ForEach(landmarks, id: \.self) { place in Button { location = place } label: { HStack { Text(place); Spacer(); if location == place { Image(systemName: "checkmark") } } } }
                    TextField("Or enter a meeting point", text: $location)
                }
                Section("Festival Map") {
                    if mapLoading { ProgressView("Checking for a festival map") }
                    else if let mapError {
                        Text(mapError).foregroundStyle(.secondary)
                        Button("Retry map download") { Task { await loadMap() } }
                    } else if map != nil {
                        Button(marker == nil ? "Choose location on map" : "Move map pin") { picking = true }
                            .disabled(!store.writable)
                    } else {
                        Text("No festival map uploaded.").foregroundStyle(.secondary)
                    }
                    if let marker {
                        if let map, marker.mapId != map.id {
                            Text("Pinned on an earlier map. Choose a point on the current map to move it.").font(.caption)
                            if let festivalID = store.festival?.id { MapMarkerPreview(festivalID: festivalID, marker: marker) }
                        } else {
                            Label("Map pin selected", systemImage: "mappin.circle.fill").font(.caption)
                            if let mapImage {
                                FestivalMapView(image: mapImage, pins: [.init(id: "selected", number: nil, marker: marker)])
                            }
                        }
                        Button("Remove map pin", role: .destructive) { self.marker = nil }.disabled(!store.writable)
                    }
                }
                Section("When · \(FestivalClock.zoneName)") { DatePicker("Meetup time", selection: $date); Text("Choose a time after your sets end, allowing time to walk. Arrival is not tracked.").font(.caption) }
                Section("Shared with your group") {
                    ForEach(store.members.filter { $0.userId != store.user?.id }, id: \.userId) { Text(store.person($0.userId)) }
                    Text(existing == nil ? "Everyone in the group can respond. Your performance attendance stays unchanged." : "The current meetup stays in place. Any rejection keeps it unchanged; everyone must accept to apply your change.").font(.caption)
                }
                Section { PrimaryButton(title: "Review meetup", enabled: store.writable && location.nonempty != nil) { review = true } }
            }.environment(\.timeZone, FestivalClock.zone)
                .task {
                    if !initialized {
                        initialized = true
                        location = existing?.location ?? ""
                        marker = existing?.marker
                        date = existing.flatMap { FestivalClock.date($0.meetupTime) }
                            ?? store.performances.first.flatMap { FestivalClock.at(hour: 20, onDayOf: $0.startTime) } ?? Date()
                    }
                    await loadMap()
                }
                .sheet(isPresented: $picking) {
                    if let map, let mapImage {
                        MapMarkerPicker(map: map, image: mapImage, marker: marker) { marker = $0 }
                    }
                }
                .navigationDestination(isPresented: $review) {
                    MeetupReviewView(existing: existing, location: location, date: date, title: title.nonempty, marker: marker)
                }
        }
    }

    private func loadMap() async {
        guard let festivalID = store.festival?.id else { mapLoading = false; return }
        mapLoading = true
        mapError = nil
        do {
            let downloaded = try await store.festivalMap(festivalID: festivalID)
            try Task.checkCancellation()
            map = downloaded
            mapImage = downloaded?.decodedImage()
            if map != nil && mapImage == nil { mapError = "The festival map image could not be read." }
        } catch is CancellationError {
            return
        } catch {
            mapError = error.localizedDescription
        }
        mapLoading = false
    }
}

struct MeetupReviewView: View {
    @Environment(AppStore.self) private var store
    let existing: Meetup?
    let location: String
    let date: Date
    let title: String?
    let marker: MapMarker?
    @State private var shared = false
    var body: some View {
        Screen {
            StatusBanner(title: shared ? (existing == nil ? "Meetup shared" : "Change proposed") : "Group meetup · preview", message: "Your plan and the group’s performances stay the same.", symbol: "person.2")
            Card {
                Eyebrow(existing == nil ? "New meetup" : "Updated meetup")
                Text(title ?? existing?.title ?? location).font(.title2.bold())
                if title != nil || existing?.title != nil { Text(location) }
                if marker != nil { Label("Map pin selected", systemImage: "mappin") }
                else if existing?.marker != nil { Label("Remove map pin", systemImage: "mappin.slash") }
                Text("\(FestivalClock.day(FestivalClock.iso(date))) · \(FestivalClock.time(FestivalClock.iso(date)))").font(.headline)
                Text("Shared with: " + store.members.filter { $0.userId != store.user?.id }.map { store.person($0.userId) }.joined(separator: ", ")).foregroundStyle(.secondary)
            }
            if existing != nil { StatusBanner(title: "Proposal · not applied", message: "Everyone must accept before the time or place changes. Any rejection keeps the original meetup.", symbol: "envelope") }
            if !shared { PrimaryButton(title: existing == nil ? "Share meetup" : "Propose change", enabled: store.writable) { Task { if await store.perform({ try await store.saveMeetup(existing: existing, location: location, date: date, title: title, marker: marker, changesMarker: marker != existing?.marker) }) { shared = true } } } }
            else { Label(existing == nil ? "Group members can now respond" : "Group members can now review your proposal", systemImage: "checkmark.circle.fill").foregroundStyle(SetSyncStyle.accent) }
        }.navigationTitle("Review change").navigationBarTitleDisplayMode(.inline)
    }
}
struct MeetupDetailView: View {
    @Environment(AppStore.self) private var store
    let meetupID: String
    @State private var edit = false
    private var meetup: Meetup? { store.meetups.first { $0.id == meetupID && $0.groupId == store.selectedGroupID } }
    var body: some View {
        Screen {
            if let meetup {
                Text(meetup.title ?? meetup.location).font(.largeTitle.bold())
                Text("\(FestivalClock.day(meetup.meetupTime)) · \(FestivalClock.time(meetup.meetupTime))").font(.title3).foregroundStyle(.secondary)
                Card {
                    Eyebrow("Your reply")
                    let reply = store.meetupReplies[meetup.id] ?? meetup.myResponse
                    Text(reply.map { "Saved reply: " + replyLabel($0) } ?? "You haven’t responded yet.")
                        .foregroundStyle(.secondary)
                    HStack {
                        replyButton("yes", meetup: meetup, selected: reply)
                        replyButton("maybe", meetup: meetup, selected: reply)
                        replyButton("no", meetup: meetup, selected: reply)
                    }.disabled(!store.writable || meetup.status == "cancelled")
                }
                Card {
                    Eyebrow("Group RSVPs")
                    ForEach(store.members, id: \.userId) { member in
                        HStack {
                            Text(store.person(member.userId))
                            Spacer()
                            let reply = member.userId == store.user?.id
                                ? store.meetupReplies[meetup.id] ?? meetup.myResponse
                                : meetup.memberResponses?[member.userId]
                            Text(replyLabel(reply, available: member.userId == store.user?.id || meetup.memberResponses != nil))
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                    }
                }
                Card {
                    Label("Meeting point", systemImage: "mappin.and.ellipse").font(.headline)
                    Text(meetup.location).font(.title3)
                    if let festivalID = store.festival?.id, let marker = meetup.marker {
                        MapMarkerPreview(festivalID: festivalID, marker: marker)
                    }
                }
                if store.offline { StatusBanner(title: "Saved meetup", message: "Recent replies and changes may not appear in this copy.", symbol: "wifi.slash") }
                ForEach(store.meetupProposals.filter { $0.meetupId == meetup.id }) { proposal in
                    NavigationLink { MeetupProposalContent(proposalID: proposal.id) } label: { Card { ActionRow(title: proposal.status == "pending" ? "Review proposed change" : "Proposal \(proposal.status)", subtitle: "From \(proposal.proposedByName)") } }.buttonStyle(.plain)
                }
                Button("Propose a time or place change") { edit = true }.disabled(meetup.status != "planned" || !store.writable || store.meetupProposals.contains { $0.meetupId == meetup.id && $0.status == "pending" && $0.isCurrent })
            } else { EmptyState(symbol: "mappin.slash", title: "Meetup unavailable", message: "Refresh the group to get the latest meetups.") }
        }.navigationTitle("Meetup").navigationBarTitleDisplayMode(.inline)
            .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
            .sheet(isPresented: $edit) { if let meetup { MeetupForm(existing: meetup) } }
    }
    @ViewBuilder private func replyButton(_ response: String, meetup: Meetup, selected: String?) -> some View {
        if selected == response {
            Button(replyLabel(response)) { respond(meetup, response) }
                .buttonStyle(.borderedProminent)
                .tint(SetSyncStyle.accent)
                .accessibilityAddTraits(.isSelected)
        } else {
            Button(replyLabel(response)) { respond(meetup, response) }.buttonStyle(.bordered)
        }
    }

    private func replyLabel(_ response: String?, available: Bool = true) -> String {
        switch response {
        case "yes": "Going"
        case "maybe": "Maybe"
        case "no": "Can’t go"
        default: available ? "No response" : "Reply unavailable"
        }
    }

    private func respond(_ meetup: Meetup, _ value: String) { Task { await store.perform { try await store.respond(meetup, response: value) } } }
}
struct MeetupProposalView: View {
    let proposalID: String
    var body: some View { SheetShell(title: "Meetup proposal") { MeetupProposalContent(proposalID: proposalID) } }
}
struct MeetupProposalContent: View {
    @Environment(AppStore.self) private var store
    let proposalID: String
    @State private var rejecting = false
    @State private var note = ""
    private var proposal: MeetupChangeProposal? { store.meetupProposals.first { $0.id == proposalID } }
    var body: some View {
        Screen {
            if let proposal {
                StatusBanner(title: "Proposal from \(proposal.proposedByName) · \(proposal.status)", message: proposal.status == "pending" ? (proposal.isCurrent ? "The current meetup stays in place until everyone accepts." : "The meetup, group membership, or festival map changed. Create a new proposal from the meetup page.") : proposal.status == "rejected" ? "The proposed change was rejected. The original meetup was kept." : proposal.status == "accepted" ? "Everyone accepted. The shared meetup has been updated." : "This proposal is no longer current.", symbol: "envelope")
                Card {
                    Eyebrow("Original meetup")
                    Text(proposal.originalLocation).font(.headline)
                    Text(FestivalClock.dateTime(proposal.originalMeetupTime))
                    if let marker = proposal.originalMarker, let festivalID = store.festival?.id {
                        MapMarkerPreview(festivalID: festivalID, marker: marker)
                    }
                }
                Card {
                    Eyebrow("Proposed change")
                    Text(proposal.proposedLocation).font(.headline)
                    Text(FestivalClock.dateTime(proposal.proposedMeetupTime))
                    if proposal.proposedMarker != proposal.originalMarker {
                        if let marker = proposal.proposedMarker, let festivalID = store.festival?.id {
                            MapMarkerPreview(festivalID: festivalID, marker: marker)
                        } else { Label("Remove map pin", systemImage: "mappin.slash") }
                    }
                }
                Card {
                    Eyebrow("Group replies")
                    ForEach(proposal.votes, id: \.userId) { vote in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack { Text(vote.userName); Spacer(); Label(vote.response.capitalized, systemImage: vote.response == "accepted" ? "checkmark.circle" : vote.response == "rejected" ? "xmark.circle" : "clock").font(.caption) }
                            if let note = vote.note, !note.isEmpty { Text(note).font(.caption).foregroundStyle(.secondary) }
                        }
                    }
                }
                if proposal.status == "pending", proposal.isCurrent, proposal.votes.contains(where: { $0.userId == store.user?.id && $0.response == "pending" }) {
                    TextField("Optional note", text: $note, axis: .vertical).textFieldStyle(.roundedBorder)
                    HStack {
                        Button("Reject", role: .destructive) { rejecting = true }.buttonStyle(.bordered)
                        PrimaryButton(title: "Accept change", enabled: store.writable) { Task { await store.perform { try await store.respondToProposal(proposal, accept: true, note: note) } } }
                    }.disabled(!store.writable)
                }
                if store.offline { Text("Saved replies may be out of date. Reconnect to vote.").font(.caption).foregroundStyle(.secondary) }
            } else { Text("Proposal unavailable. Refresh the group.") }
        }.navigationTitle("Meetup proposal").navigationBarTitleDisplayMode(.inline)
            .refreshable { if !store.offline { await store.perform { try await store.refreshMeetupState() } } }
            .confirmationDialog("Reject this proposed change?", isPresented: $rejecting, titleVisibility: .visible) {
                Button("Reject proposal", role: .destructive) { if let proposal { Task { await store.perform { try await store.respondToProposal(proposal, accept: false, note: note) } } } }
            } message: { Text("The original meetup time and place will stay unchanged. The group will see your reply.") }
    }
}

struct MeetupListView: View {
    @Environment(AppStore.self) private var store
    @State private var create = false
    var body: some View {
        Screen {
            NavigationLink("Reunion Map", destination: ReunionMapView())
            if store.meetups.isEmpty { EmptyState(symbol: "mappin.and.ellipse", title: "Find each other between sets", message: "Share a time and place for the group to reunite.") }
            ForEach(store.meetups.sorted { FestivalClock.before($0.meetupTime, $1.meetupTime) }) { meetup in
                NavigationLink { MeetupDetailView(meetupID: meetup.id) } label: { Card { ActionRow(title: meetup.title ?? meetup.location, subtitle: "\(FestivalClock.day(meetup.meetupTime)) · \(FestivalClock.time(meetup.meetupTime))\n\(meetup.status.capitalized)") } }.buttonStyle(.plain)
            }
            PrimaryButton(title: "New meetup", symbol: "plus", enabled: store.writable) { create = true }
        }.navigationTitle("Group meetups").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $create) { MeetupForm() }
    }
}
