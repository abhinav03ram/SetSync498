import SwiftUI
struct GroupView: View {
    @Environment(AppStore.self) private var store
    @State private var creating = false
    @State private var inviting = false
    @State private var removing: GroupMember?
    @State private var showSettings = false
    var body: some View {
        Screen {
            if store.groups.isEmpty {
                EmptyState(symbol: "person.3", title: "Better with your crew", message: "Create a festival group, invite friends, and build a plan around everyone’s favorites.")
                PrimaryButton(title: "Create group", symbol: "plus", enabled: store.writable) { creating = true }
            } else {
                FestivalHeader()
                if store.groups.count > 1 {
                    Menu { ForEach(store.groups) { group in Button(group.name) { Task { await store.perform { try await store.selectGroup(group.id) } } } } } label: { Label("Switch group", systemImage: "arrow.left.arrow.right") }.disabled(!store.writable)
                }
                Card {
                    HStack { Text(store.group?.name ?? "Your group").font(.title2.bold()); Spacer(); Text(store.isOrganizer ? "Organizer" : "Member").font(.caption).padding(7).background(.quaternary, in: Capsule()) }
                    Text(store.festival?.location ?? "Festival planning, together").font(.subheadline).foregroundStyle(.secondary)
                    Text("Group ID: \(store.selectedGroupID ?? "")").font(.caption2).foregroundStyle(.secondary).textSelection(.enabled)
                }
                Eyebrow("Members · \(store.members.count)")
                Card {
                    ForEach(store.members, id: \.userId) { member in
                        HStack {
                            Text(String(store.person(member.userId).prefix(1))).font(.headline).frame(width: 38, height: 38).background(.quaternary, in: Circle())
                            VStack(alignment: .leading, spacing: 3) { Text(store.person(member.userId) + (member.userId == store.user?.id ? " (you)" : "")).fontWeight(.medium); Text(member.userId == store.group?.creatorId ? "Organizer" : "Member").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            if store.isOrganizer && member.userId != store.user?.id { Button("Remove", role: .destructive) { removing = member }.font(.caption).disabled(!store.writable) }
                        }
                        if member.userId != store.members.last?.userId { Divider() }
                    }
                    ForEach(store.sentInvitations.filter { $0.groupId == store.selectedGroupID && $0.status == "pending" }) { invitation in
                        Label("\(store.person(invitation.invitedUserId)) · invited", systemImage: "envelope").font(.subheadline).foregroundStyle(.secondary)
                    }
                    Button { inviting = true } label: { Label("Invite friends", systemImage: "person.badge.plus").frame(maxWidth: .infinity, alignment: .leading) }.disabled(!store.writable)
                }
                Eyebrow("Festival")
                NavigationLink { FestivalDataView() } label: { Card { ActionRow(title: "Festival data", subtitle: "Lineup, stages, and published times", symbol: "music.note.list") } }.buttonStyle(.plain)
                Button { creating = true } label: { Label("Create another group", systemImage: "plus") }.disabled(!store.writable)
            }
            if !store.invitations.filter({ $0.status == "pending" }).isEmpty {
                Eyebrow("Invitations for you")
                ForEach(store.invitations.filter { $0.status == "pending" }) { invitation in
                    Card {
                        Text("Join \(store.groups.first { $0.id == invitation.groupId }?.name ?? "a festival group")").font(.headline)
                        Text("Invited by \(store.person(invitation.invitedBy))").font(.subheadline).foregroundStyle(.secondary)
                        HStack {
                            Button("Decline", role: .destructive) { Task { await store.perform { try await store.respondInvitation(invitation, accept: false) } } }
                            Spacer()
                            Button("Accept invitation") { Task { await store.perform { try await store.respondInvitation(invitation, accept: true) } } }.buttonStyle(.borderedProminent)
                        }.disabled(!store.writable)
                    }
                }
            }
        }
        .navigationTitle("Group")
        .toolbar { ToolbarItem(placement: .topBarTrailing) { Button { showSettings = true } label: { Image(systemName: "person.crop.circle") }.accessibilityLabel("Account and offline settings") } }
        .sheet(isPresented: $creating) { CreateGroupView() }
        .sheet(isPresented: $inviting) { InviteView() }
        .sheet(isPresented: $showSettings) { AccountView() }
        .confirmationDialog("Remove \(removing.map { store.person($0.userId) } ?? "member")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible) {
            if let member = removing { Button("Remove member", role: .destructive) { Task { await store.perform { try await store.removeMember(member.userId) }; removing = nil } } }
            Button("Keep member", role: .cancel) { removing = nil }
        } message: { Text("They will no longer count toward group planning. They need a new invitation to rejoin.") }
        .refreshable { if !store.offline { await store.perform { try await store.refresh() } } }
    }
}
struct CreateGroupView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var festivalID = ""
    var body: some View {
        SheetShell(title: "Create group") {
            Form {
                Section("Group name") { TextField("e.g. Forest Crew", text: $name) }
                Section("Choose a festival") {
                    NavigationLink { FestivalPickerView(selection: $festivalID) } label: { ActionRow(title: store.festivals.first { $0.id == festivalID }?.name ?? "Choose a festival", subtitle: "Search festivals or add a new one") }
                    Text("You’ll be the organizer. Friends can join after you send them an invitation.").font(.footnote)
                }
                Section { PrimaryButton(title: "Create group", enabled: store.writable && name.nonempty != nil && !festivalID.isEmpty) { Task { if await store.perform({ try await store.createGroup(name: name.trimmingCharacters(in: .whitespacesAndNewlines), festivalID: festivalID) }) { dismiss() } } } }
            }
        }
    }
}
struct InviteView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var selected: Set<String> = []
    @State private var userID = ""
    @State private var queue: [String] = []
    private var contacts: [String] { DemoFixture.people.keys.filter { id in !store.members.contains { $0.userId == id } && id != store.user?.id }.sorted() }
    var body: some View {
        SheetShell(title: "Invite friends") {
            Form {
                Section { Text("Invite friends to \(store.group?.name ?? "your group"). They can review the invitation before joining.") }
                if store.isDemo {
                    Section("Demo contacts") {
                        ForEach(contacts, id: \.self) { id in Button { if selected.contains(id) { selected.remove(id) } else { selected.insert(id) } } label: { HStack { Text(store.person(id)); Spacer(); Image(systemName: selected.contains(id) ? "checkmark.circle.fill" : "circle") } } }
                        if contacts.isEmpty { Text("All demo contacts are already members. Remove a member to invite them again.").foregroundStyle(.secondary) }
                    }
                }
                Section("Invite by SetSync user ID") {
                    TextField("Friend’s user ID", text: $userID).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Add to invitations") { if let id = userID.nonempty, UUID(uuidString: id) != nil, !queue.contains(id) { queue.append(id); userID = "" } }.disabled(UUID(uuidString: userID) == nil)
                    ForEach(queue, id: \.self) { id in HStack { Text(store.person(id)); Spacer(); Button("Remove") { queue.removeAll { $0 == id } } } }
                }
                Section { PrimaryButton(title: "Send \(Set(queue).union(selected).count) invitations", enabled: store.writable && !Set(queue).union(selected).isEmpty) {
                    Task { if await store.perform({ try await store.invite(Array(Set(queue).union(selected))) }) { dismiss() } }
                } }
            }
        }
    }
}
struct AccountView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        SheetShell(title: "Your account") {
            Form {
                Section { Text(store.user?.name ?? "").font(.headline); Text(store.user?.email ?? ""); Text(store.user?.id ?? "").font(.caption).textSelection(.enabled) }
                Section("On this phone") {
                    if let date = store.savedAt { Text("Saved \(date.formatted(date: .abbreviated, time: .shortened))") }
                    Button("Save lineup and plan offline") { do { try store.saveOffline() } catch { store.errorMessage = error.localizedDescription } }.disabled(store.offline || store.busy)
                    Button("Open saved copy") { do { try store.openSavedCopy(); dismiss() } catch { store.errorMessage = error.localizedDescription } }.disabled(!store.hasSavedCopy)
                    if store.offline { Button("Reconnect") { Task { if await store.perform({ try await store.reconnect() }) { dismiss() } } } }
                    Text("Saved copies are read-only. Newer group changes may exist. Signing out removes the saved copy.").font(.caption)
                }
                if store.isDemo {
                    Section("Demo starting point") {
                        ForEach(DemoScenario.allCases) { scenario in
                            Button(scenario.rawValue) { Task { if await store.perform({ try await store.resetDemo(scenario) }) { store.scope = scenario == .overlap || scenario == .walking ? .mine : .group; store.tab = scenario == .noGroup ? 2 : 0; dismiss() } } }.disabled(!store.writable)
                        }
                        Text("Resets the fictional session so you can try each prototype task.").font(.caption)
                    }
                }
                Section { Button("Sign out", role: .destructive) { Task { await store.signOut(); dismiss() } }.disabled(store.busy) }
            }
        }
    }
}
