import SwiftUI
struct GroupView: View {
    @Environment(AppStore.self) private var store
    @State private var creating = false
    @State private var memberDraft: MemberChangesDraft?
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
                HStack {
                    Eyebrow("Members · \(store.members.count)")
                    Spacer()
                    Button { if let id = store.selectedGroupID { memberDraft = MemberChangesDraft(groupID: id) } } label: { Label("Edit", systemImage: "pencil") }.font(.subheadline.weight(.medium)).disabled(!store.writable)
                }
                Card {
                    ForEach(store.members, id: \.userId) { member in
                        HStack {
                            Text(String(store.person(member.userId).prefix(1))).font(.headline).frame(width: 38, height: 38).background(.quaternary, in: Circle())
                            VStack(alignment: .leading, spacing: 3) { Text(store.person(member.userId) + (member.userId == store.user?.id ? " (you)" : "")).fontWeight(.medium); Text(member.userId == store.group?.creatorId ? "Organizer" : "Member").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            if store.isOrganizer {
                                Button { if let id = store.selectedGroupID { memberDraft = MemberChangesDraft(groupID: id, initialRemoval: member.userId) } } label: { Image(systemName: "minus.circle.fill").font(.title3).foregroundStyle(.red) }.frame(minWidth: 44, minHeight: 44).accessibilityLabel("Remove " + store.person(member.userId)).disabled(!store.writable || member.userId == store.user?.id || member.userId == store.group?.creatorId)
                            }
                        }
                        if member.userId != store.members.last?.userId { Divider() }
                    }
                    ForEach(store.sentInvitations.filter { $0.groupId == store.selectedGroupID && $0.status == "pending" }) { invitation in
                        Label("\(store.person(invitation.invitedUserId)) · invited", systemImage: "envelope").font(.subheadline).foregroundStyle(.secondary)
                    }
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
        .sheet(item: $memberDraft) { draft in MemberEditorView(draft: draft) }
        .sheet(isPresented: $showSettings) { AccountView() }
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
struct MemberEditorView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let draft: MemberChangesDraft
    @State private var userID = ""
    private var existingIDs: Set<String> { Set(store.members.map(\.userId)).union(store.sentInvitations.filter { $0.status == "pending" }.map(\.invitedUserId)) }
    private var contacts: [String] { DemoFixture.people.keys.filter { !existingIDs.contains($0) && $0 != store.user?.id }.sorted() }
    private var typedID: String? { userID.nonempty.flatMap { UUID(uuidString: $0)?.uuidString.lowercased() } }
    var body: some View {
        SheetShell(title: "Edit members") {
            Form {
                Section("In \(store.group?.name ?? "your group")") {
                    ForEach(store.members, id: \.userId) { member in
                        let removing = draft.removalIDs.contains(member.userId)
                        HStack {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(store.person(member.userId) + (member.userId == store.user?.id ? " (you)" : "")).fontWeight(.medium).strikethrough(removing).foregroundStyle(removing ? Color.red : .primary)
                                Text(removing ? "Will be removed" : member.userId == store.group?.creatorId ? "Organizer" : "Member").font(.caption).foregroundStyle(removing ? Color.red : .secondary)
                            }
                            Spacer()
                            if removing { Button("Undo") { draft.removalIDs.remove(member.userId) }.font(.subheadline.weight(.semibold)) }
                            else if store.isOrganizer {
                                Button { draft.removalIDs.insert(member.userId) } label: { Image(systemName: "minus.circle.fill").font(.title3).foregroundStyle(.red) }.frame(minWidth: 44, minHeight: 44).accessibilityLabel("Stage removal of " + store.person(member.userId)).disabled(member.userId == store.user?.id || member.userId == store.group?.creatorId)
                            }
                        }.listRowBackground(removing ? Color.red.opacity(0.10) : Color(uiColor: .secondarySystemGroupedBackground))
                    }
                }
                if store.isDemo {
                    Section("Invite contacts") {
                        ForEach(contacts, id: \.self) { id in invitationRow(id) }
                        if contacts.isEmpty { Text("All demo contacts are already members or invited.").font(.caption).foregroundStyle(.secondary) }
                    }
                }
                Section("Invite by SetSync user ID") {
                    HStack {
                        TextField("Friend’s user ID", text: $userID).textInputAutocapitalization(.never).autocorrectionDisabled()
                        Button("Add") { if let id = typedID { draft.invitationIDs.insert(id); userID = "" } }.disabled(typedID == nil || existingIDs.contains(typedID ?? "") || draft.invitationIDs.contains(typedID ?? ""))
                    }
                    ForEach(draft.invitationIDs.filter { !store.isDemo || !contacts.contains($0) }.sorted(), id: \.self) { id in invitationRow(id) }
                }
            }.disabled(!store.writable)
                .safeAreaInset(edge: .bottom) {
                    VStack(spacing: 6) {
                        PrimaryButton(title: "Confirm changes", enabled: store.writable && draft.hasChanges) { Task { if await store.perform({ try await draft.confirm(store: store) }) { dismiss() } } }
                        Text("Invite \(draft.invitationIDs.count) · Remove \(draft.removalIDs.count)").font(.caption).foregroundStyle(.secondary)
                    }.padding(16).background(.regularMaterial)
                }
        }.interactiveDismissDisabled(store.busy)
    }
    private func invitationRow(_ id: String) -> some View {
        let selected = draft.invitationIDs.contains(id)
        return Button { if selected { draft.invitationIDs.remove(id) } else { draft.invitationIDs.insert(id) } } label: {
            HStack {
                Image(systemName: selected ? "checkmark.square.fill" : "square").font(.title3).foregroundStyle(selected ? Color.green : .secondary)
                Text(store.person(id)).foregroundStyle(.primary)
                Spacer()
                if selected { Text("Will be invited").font(.caption).foregroundStyle(.green) }
            }.frame(minHeight: 36)
        }.accessibilityLabel("Invite " + store.person(id)).accessibilityValue(selected ? "Selected" : "Not selected")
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
