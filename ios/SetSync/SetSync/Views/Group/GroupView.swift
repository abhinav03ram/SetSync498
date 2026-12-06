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
                }
                HStack {
                    Eyebrow("Members · \(store.members.count)")
                    Spacer()
                    // Only the organizer can invite or remove members (the server enforces this too).
                    if store.isOrganizer {
                        Button { if let id = store.selectedGroupID { memberDraft = MemberChangesDraft(groupID: id) } } label: { Label("Edit", systemImage: "pencil") }.font(.subheadline.weight(.medium)).disabled(!store.writable)
                    }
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
                        Label("\(invitation.invitedUserName ?? store.person(invitation.invitedUserId)) · invited", systemImage: "envelope").font(.subheadline).foregroundStyle(.secondary)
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
                        Text("Join \(invitation.groupName ?? store.groups.first { $0.id == invitation.groupId }?.name ?? "a festival group")").font(.headline)
                        Text("Invited by \(invitation.invitedByName ?? store.person(invitation.invitedBy))").font(.subheadline).foregroundStyle(.secondary)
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
    @State private var email = ""
    private var existingIDs: Set<String> { Set(store.members.map(\.userId)).union(store.sentInvitations.filter { $0.status == "pending" }.map(\.invitedUserId)) }
    /// Emails of current members, so the organizer can't queue an invite for someone already in the group.
    private var memberEmails: Set<String> { Set(store.members.compactMap { $0.email?.lowercased() }) }
    /// Demo-only one-tap contacts, keyed by their demo email so they share the email invite path.
    private var contacts: [String] { DemoFixture.people.keys.filter { !existingIDs.contains($0) && $0 != store.user?.id }.sorted().compactMap(DemoFixture.email) }
    /// The typed email, trimmed and lowercased, or nil while it doesn't look like an address.
    /// The server decides whether an account actually uses it.
    private var typedEmail: String? {
        let value = email.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return value.wholeMatch(of: /[^\s@]+@[^\s@]+\.[^\s@]+/) == nil ? nil : value
    }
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
                if store.isDemo && store.isOrganizer {
                    Section("Invite contacts") {
                        ForEach(contacts, id: \.self) { contact in invitationRow(contact) }
                        if contacts.isEmpty { Text("All demo contacts are already members or invited.").font(.caption).foregroundStyle(.secondary) }
                    }
                }
                if store.isOrganizer { Section {
                    HStack {
                        // An explicit grey prompt, so the empty field doesn't look already filled in.
                        TextField("Friend’s email", text: $email, prompt: Text("friend@example.com").foregroundStyle(.secondary)).keyboardType(.emailAddress).textContentType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled()
                        Button("Add") { if let value = typedEmail { draft.invitationEmails.insert(value); email = "" } }.disabled(typedEmail == nil || memberEmails.contains(typedEmail ?? "") || draft.invitationEmails.contains(typedEmail ?? ""))
                            // Borderless keeps the tap target on the button only; by default a Form
                            // row with a button tints and triggers the whole row, field included.
                            .buttonStyle(.borderless)
                    }
                    ForEach(draft.invitationEmails.filter { !store.isDemo || !contacts.contains($0) }.sorted(), id: \.self) { address in invitationRow(address) }
                } header: { Text("Invite by email") } footer: { Text("Use the email your friend signed up with. They’ll see the invitation next time they open SetSync.") } }
            }.disabled(!store.writable)
                .safeAreaInset(edge: .bottom) {
                    VStack(spacing: 6) {
                        PrimaryButton(title: "Confirm changes", enabled: store.writable && draft.hasChanges) { Task { if await store.perform({ try await draft.confirm(store: store) }) { dismiss() } } }
                        Text("Invite \(draft.invitationEmails.count) · Remove \(draft.removalIDs.count)").font(.caption).foregroundStyle(.secondary)
                    }.padding(16).background(.regularMaterial)
                }
        }.interactiveDismissDisabled(store.busy)
    }
    /// Demo contacts show their name; typed invites show the email, since the
    /// app can't know whose account it is until the server accepts the invite.
    private func inviteeLabel(_ address: String) -> String {
        DemoFixture.people.first { DemoFixture.email($0.key) == address }?.value ?? address
    }
    private func invitationRow(_ address: String) -> some View {
        let selected = draft.invitationEmails.contains(address)
        return Button { if selected { draft.invitationEmails.remove(address) } else { draft.invitationEmails.insert(address) } } label: {
            HStack {
                Image(systemName: selected ? "checkmark.square.fill" : "square").font(.title3).foregroundStyle(selected ? Color.green : .secondary)
                Text(inviteeLabel(address)).foregroundStyle(.primary)
                Spacer()
                if selected { Text("Will be invited").font(.caption).foregroundStyle(.green) }
            }.frame(minHeight: 36)
        }.accessibilityLabel("Invite " + inviteeLabel(address)).accessibilityValue(selected ? "Selected" : "Not selected")
    }
}
struct AccountView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        SheetShell(title: "Your account") {
            Form {
                Section { Text(store.user?.name ?? "").font(.headline); Text(store.user?.email ?? "").textSelection(.enabled) }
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
