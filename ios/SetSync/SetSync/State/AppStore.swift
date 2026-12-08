import Foundation
import Observation
import Network

@MainActor @Observable
final class AppStore {
    let repository: any SetSyncRepository
    var user: User?
    var festivals: [Festival] = [] { didSet { syncFestivalClock() } }
    var groups: [Group] = [] { didSet { syncFestivalClock() } }
    var selectedGroupID: String? { didSet { syncFestivalClock() } }
    var browsingFestivalID: String? { didSet { syncFestivalClock() } }
    /// The selected group's lineup: the published festival sets plus sets the group added.
    var performances: [Performance] = []
    /// Stages the selected group can schedule on: published ones plus ones it added.
    var stages: [Stage] = []
    var members: [GroupMember] = []
    var preferences: [ArtistPreference] = []
    var invitations: [Invitation] = []
    var sentInvitations: [Invitation] = []
    var schedules: [Schedule] = []
    var personalItems: [ScheduleItem] = []
    var meetups: [Meetup] = []
    var meetupProposals: [MeetupChangeProposal] = []
    var constraints: [SchedulingConstraint] = []
    var options: [ScheduleOption] = []
    private(set) var optionDiagnostics: [ScheduleDiagnostic] = []
    private(set) var optionObjective: ScheduleObjective?
    var walkingMinutes = UserDefaults.standard.object(forKey: "walkingMinutes") as? Int ?? 15 {
        didSet { UserDefaults.standard.set(walkingMinutes, forKey: "walkingMinutes") }
    }
    private struct OptionsContext: Equatable {
        let groupID: String?
        var scheduleID: String?
        var revision: Int?
        let ownPreferences: String
        let walkingMinutes: Int
        let inputs: [[String]]
    }
    private var optionsContext: OptionsContext?
    var artistNames: [String: String] = [:]
    var stageNames: [String: String] = [:]
    var userNames: [String: String] = [:]
    var errorMessage: String?
    var preferenceConfirmation: PreferenceConfirmation?
    var notice: String? { didSet { if notice != nil { preferenceConfirmation = nil } } }
    var busy = false
    var offline = false
    var savedAt: Date?
    private var savedMaps: [FestivalMap] = []
    private var savedCurrentMapID: String?
    var scope = PlanScope.group
    var tab = 0
    var sheetIDs: [UUID] = []
    var meetupReplies: [String: String] = [:]
    private var started = false
    private var authenticated = false
    @ObservationIgnored private var monitor: NWPathMonitor?
    private let cacheURL: URL

    init(repository: any SetSyncRepository, cacheURL: URL? = nil) {
        self.repository = repository
        self.cacheURL = cacheURL ?? URL.applicationSupportDirectory.appendingPathComponent(repository.isDemo ? "SetSync/demo-snapshot.json" : "SetSync/api-snapshot.json")
        if repository.isDemo { artistNames = DemoFixture.artists; stageNames = DemoFixture.stages; userNames = DemoFixture.people }
    }
    var isDemo: Bool { repository.isDemo }
    var group: Group? { groups.first { $0.id == selectedGroupID } }
    var festival: Festival? { festivals.first { $0.id == (group?.festivalId ?? browsingFestivalID) } }
    /// Show times in the zone of the festival being viewed, so "6 pm" at the festival reads as 6 pm.
    private func syncFestivalClock() { FestivalClock.zone = FestivalClock.zone(for: festival) }
    var isOrganizer: Bool { user.map { $0.id == group?.creatorId } ?? false }
    /// Any group member can add sets to the group's own lineup.
    var canAddPerformances: Bool { selectedGroupID != nil }
    /// Published sets are read-only; a set a group added can be changed by that group's members.
    func canEdit(_ performance: Performance) -> Bool { performance.groupId != nil && performance.groupId == selectedGroupID }
    var activeSchedule: Schedule? { schedules.first(where: \.isActive) }
    var canEditGroupSchedule: Bool { isOrganizer && !offline && activeSchedule?.items != nil }
    var groupItems: [ScheduleItem] { activeSchedule?.items ?? [] }
    var visibleItems: [ScheduleItem] { (scope == .mine ? personalItems : groupItems).sorted { FestivalClock.before($0.startTime, $1.startTime) } }
    var days: [String] { Array(Set(performances.map { FestivalClock.dayKey($0.startTime) })).sorted() }
    var hasSavedCopy: Bool { FileManager.default.fileExists(atPath: cacheURL.path) }
    var writable: Bool { !offline && !busy }
    var myPreferences: [ArtistPreference] { preferences.filter { $0.userId == user?.id } }
    var myPreferencesFingerprint: String {
        myPreferences
            .sorted { $0.artistId < $1.artistId }
            .map { "\($0.artistId)=\($0.priority)" }
            .joined(separator: ";")
    }
    var preferencesChangedSinceGeneration: Bool {
        guard let optionsContext, optionsContext.groupID == selectedGroupID else { return false }
        return optionsContext.ownPreferences != myPreferencesFingerprint
    }
    var optionsAreStale: Bool {
        guard let optionsContext else { return false }
        return optionsContext != currentOptionsContext
    }
    private var currentOptionsContext: OptionsContext {
        OptionsContext(
            groupID: selectedGroupID, scheduleID: activeSchedule?.id, revision: activeSchedule?.revision,
            ownPreferences: myPreferencesFingerprint, walkingMinutes: walkingMinutes, inputs: schedulingInputs
        )
    }
    private var schedulingInputs: [[String]] {
        [
            members.map(\.userId).sorted(),
            preferences.map { "\($0.userId)=\($0.artistId)=\($0.priority)" }.sorted(),
            constraints.map { "\($0.id)=\($0.userId ?? "")=\($0.type)=\($0.parametersJson)" }.sorted(),
            performances.map { "\($0.id)=\($0.artistId)=\($0.stageId)=\($0.startTime)=\($0.endTime)" }.sorted()
        ]
    }
    var groupPath: String { "groups/\(selectedGroupID ?? "")" }
    func artist(_ id: String) -> String { artistNames[id] ?? performances.first(where: { $0.artistId == id })?.artistName ?? "Artist · \(id.shortID)" }
    func stage(_ id: String) -> String { stageNames[id] ?? stages.first(where: { $0.id == id })?.name ?? performances.first(where: { $0.stageId == id })?.stageName ?? "Stage · \(id.shortID)" }
    func person(_ id: String) -> String { id == user?.id ? (user?.name ?? "You") : userNames[id] ?? members.first(where: { $0.userId == id })?.name ?? "Member · \(id.shortID)" }
    func priority(_ id: String) -> Priority? { myPreferences.first(where: { $0.artistId == id }).flatMap { Priority(rawValue: $0.priority) } }
    func performance(_ item: ScheduleItem) -> Performance? { performances.first { $0.id == item.performanceId } }
    func title(_ item: ScheduleItem) -> String { performance(item).map { artist($0.artistId) } ?? item.breakName ?? item.itemType.capitalized }
    func subtitle(_ item: ScheduleItem) -> String { performance(item).map { stage($0.stageId) } ?? item.breakLocation ?? (item.itemType == "break" ? "" : "Planning input") }
    func attendance(_ item: ScheduleItem) -> String { item.userId.map { person($0) } ?? "Whole group" }
    /// The option's change explanation for the signed-in member, if the server provided one.
    func changes(_ option: ScheduleOption) -> OptionChanges? { user.flatMap { details(option).changes[$0.id] } }
    func details(_ option: ScheduleOption) -> OptionDetails { (try? APIClient.decoder().decode(OptionDetails.self, from: Data(option.detailsJson.utf8))) ?? OptionDetails(explanation: "Review the server-provided details below.") }

    func start() async {
        guard !started else { return }; started = true
        if isDemo { _ = await perform { try await self.authenticate(email: "alex@example.com", password: "demo-password", name: nil) } }
    }
    @discardableResult func perform(_ action: () async throws -> Void) async -> Bool {
        guard !busy else { return false }
        busy = true; errorMessage = nil
        defer { busy = false }
        do { try await action(); return true }
        catch is CancellationError { return false }
        catch { errorMessage = error.localizedDescription; return false }
    }
    func requireOnline() throws {
        if offline { throw APIError(code: "offline", message: "You’re viewing a saved copy. Reconnect before making changes.") }
    }
    func authenticate(email: String, password: String, name: String?) async throws {
        try requireOnline()
        let request = try name.map { try APIRequest.write("auth/register", RegistrationRequest(name: $0, email: email, password: password)) } ?? APIRequest.write("auth/login", LoginRequest(email: email, password: password))
        let auth: AuthResponse = try await repository.execute(request)
        await repository.setToken(auth.accessToken); authenticated = true; user = auth.user
        try await refresh()
    }
    func signOut() async {
        await repository.setToken(nil); authenticated = false
        clearSelection()
        user = nil; groups = []; festivals = []; invitations = []; selectedGroupID = nil; browsingFestivalID = nil; errorMessage = nil; notice = nil; offline = false; savedAt = nil; savedMaps = []; savedCurrentMapID = nil
        if !isDemo { artistNames = [:]; stageNames = [:]; userNames = [:] }
        try? FileManager.default.removeItem(at: cacheURL)
    }
    func refresh() async throws {
        try requireOnline()
        let me: User = try await repository.execute(APIRequest("users/me"))
        async let fs = repository.festivals()
        async let gs = repository.groups()
        async let ins: [Invitation] = repository.execute(APIRequest("invitations"))
        let (fetchedFestivals, fetchedGroups, fetchedInvitations) = try await (fs, gs, ins)
        user = me; festivals = fetchedFestivals; groups = fetchedGroups; invitations = fetchedInvitations
        if !groups.contains(where: { $0.id == selectedGroupID }) {
            clearSelection()
            selectedGroupID = groups.first?.id
        }
        browsingFestivalID = group?.festivalId ?? festivals.first?.id
        try await loadSelection()
    }
    func selectGroup(_ id: String) async throws {
        try requireOnline(); selectedGroupID = id; browsingFestivalID = group?.festivalId
        // Never show a previous group's private plan under the new group title.
        clearSelection(); try await loadSelection()
    }
    private func clearSelection() {
        preferenceConfirmation = nil; performances = []; stages = []; members = []; preferences = []; schedules = []; personalItems = []; meetups = []; meetupProposals = []; constraints = []; sentInvitations = []; meetupReplies = [:]
        clearOptionResults()
    }
    private func clearOptionResults() {
        options = []
        optionDiagnostics = []
        optionObjective = nil
        optionsContext = nil
    }
    func loadSelection() async throws {
        guard let groupID = selectedGroupID else {
            // Browsing without a group: only the published lineup exists.
            if let festivalID = festival?.id { performances = try await repository.performances(festivalID: festivalID) }
            stages = []
            return
        }
        async let lineup: [Performance] = repository.execute(APIRequest("groups/\(groupID)/performances"))
        async let groupStages: [Stage] = repository.execute(APIRequest("groups/\(groupID)/stages"))
        (performances, stages) = try await (lineup, groupStages)
        let path = groupPath
        async let ms: [GroupMember] = repository.execute(APIRequest(path + "/members"))
        async let ps: [ArtistPreference] = repository.execute(APIRequest(path + "/preferences"))
        async let ss = repository.schedules(groupID: selectedGroupID!)
        async let personal: [ScheduleItem] = repository.execute(APIRequest(path + "/personal-schedule"))
        async let meets: [Meetup] = repository.execute(APIRequest(path + "/meetups"))
        async let savedOptions: ScheduleGenerationResponse = repository.execute(
            APIRequest(path + "/schedule-options", query: ["include_diagnostics": "true"])
        )
        async let proposals: [MeetupChangeProposal] = repository.execute(APIRequest(path + "/meetup-proposals"))
        async let inputs: [SchedulingConstraint] = repository.execute(APIRequest(path + "/constraints"))
        let result = try await (ms, ps, ss, personal, meets, inputs, savedOptions, proposals)
        meetupReplies = currentReplies(for: result.4)
        let storedGeneration = result.6
        let diagnostics = storedGeneration.diagnostics ?? []
        let loadedDifferentResult = options.map(\.id) != storedGeneration.options.map(\.id) || optionDiagnostics != diagnostics
        members = result.0; preferences = result.1; schedules = result.2; personalItems = result.3; meetups = result.4; constraints = result.5; meetupProposals = result.7
        options = storedGeneration.options
        optionDiagnostics = diagnostics
        if let active = activeSchedule {
            let detail: Schedule = try await repository.execute(APIRequest(path + "/schedules/" + active.id))
            if let index = schedules.firstIndex(where: { $0.id == detail.id }) {
                schedules[index] = detail
                if detail.items == nil, let applied = options.last(where: { $0.scheduleId == detail.id }) {
                    schedules[index].items = details(applied).items
                }
            }
        }
        if loadedDifferentResult && (!options.isEmpty || !optionDiagnostics.isEmpty) {
            optionObjective = nil
            optionsContext = currentOptionsContext
        }
    }
    func createGroup(name: String, festivalID: String) async throws {
        try requireOnline()
        let created: Group = try await repository.execute(try .write("groups", GroupCreateRequest(name: name, festivalId: festivalID)))
        groups.append(created); try await selectGroup(created.id); notice = "\(created.name) created. Invite your friends next."
    }
    /// Sends one invitation per email. Throws the server's message (for example,
    /// no account uses that email) and stops at the first failure.
    func invite(emails: [String]) async throws {
        try requireOnline()
        for email in emails {
            let invitation: Invitation = try await repository.execute(try .write(groupPath + "/invitations", InvitationCreateRequest(email: email)))
            sentInvitations.append(invitation)
        }
        notice = "Invitations sent"
    }
    func respondInvitation(_ invitation: Invitation, accept: Bool) async throws {
        try requireOnline()
        let _: Invitation = try await repository.execute(APIRequest("invitations/\(invitation.id)/\(accept ? "accept" : "reject")", method: "POST"))
        try await refresh(); notice = accept ? "Invitation accepted" : "Invitation declined"
    }
    func removeMember(_ id: String) async throws {
        try requireOnline()
        let _: EmptyResponse = try await repository.execute(APIRequest(groupPath + "/members/" + id, method: "DELETE"))
        members.removeAll { $0.userId == id }; notice = "Member removed"
    }
    func setPriority(_ artistID: String, _ priority: Priority?) async throws {
        try requireOnline()
        let path = groupPath + "/preferences/" + artistID
        if let priority {
            let result: ArtistPreference = try await repository.execute(try .write(path, method: "PUT", ArtistPreferenceRequest(priority: priority.rawValue)))
            preferences.removeAll { $0.userId == user?.id && $0.artistId == artistID }; preferences.append(result)
        } else {
            let _: EmptyResponse = try await repository.execute(APIRequest(path, method: "DELETE"))
            preferences.removeAll { $0.userId == user?.id && $0.artistId == artistID }
        }
        notice = "Preference saved for \(artist(artistID))"
    }
    func changePreference(_ artistID: String, to priority: Priority?) async throws {
        guard let groupID = selectedGroupID, let userID = user?.id else { return }
        let previous = self.priority(artistID)
        try await setPriority(artistID, priority)
        notice = nil
        preferenceConfirmation = PreferenceConfirmation(groupID: groupID, userID: userID, artistID: artistID, previous: previous, current: priority)
    }
    func undoPreference(_ confirmation: PreferenceConfirmation) async throws {
        guard selectedGroupID == confirmation.groupID, user?.id == confirmation.userID, priority(confirmation.artistID) == confirmation.current else {
            throw APIError(code: "preference", message: "This preference has changed. Review the current choice before editing it.")
        }
        try await setPriority(confirmation.artistID, confirmation.previous)
        notice = nil
        preferenceConfirmation = nil
        notice = "Preference change undone"
    }
    /// Adds a set to the selected group's lineup, or edits one the group added.
    /// Other groups at the same festival never see it.
    func savePerformance(existing: Performance?, artistID: String, stageID: String, start: Date, end: Date) async throws {
        try requireOnline()
        guard end > start else { throw APIError(code: "validation", message: "End time must be after start time.") }
        guard selectedGroupID != nil else { throw APIError(code: "group", message: "Choose a group before adding performances.") }
        if let existing {
            guard canEdit(existing) else { throw APIError(code: "permission", message: "Published festival performances can’t be changed.") }
            let _: Performance = try await repository.execute(try .write(groupPath + "/performances/" + existing.id, method: "PATCH", PerformanceUpdateRequest(artistId: artistID, stageId: stageID, startTime: FestivalClock.iso(start), endTime: FestivalClock.iso(end))))
            // New times move saved plan items on the server; reload so plans match.
            try await loadSelection()
        } else {
            let result: Performance = try await repository.execute(try .write(groupPath + "/performances", PerformanceCreateRequest(artistId: artistID, stageId: stageID, startTime: FestivalClock.iso(start), endTime: FestivalClock.iso(end))))
            performances.removeAll { $0.id == result.id }; performances.append(result)
        }
        notice = "Performance saved for your group"
    }
    func deletePerformance(_ performance: Performance) async throws {
        try requireOnline()
        guard canEdit(performance) else { throw APIError(code: "permission", message: "Published festival performances can’t be deleted.") }
        let _: EmptyResponse = try await repository.execute(APIRequest(groupPath + "/performances/" + performance.id, method: "DELETE"))
        // The server also removes it from the group's plans.
        try await loadSelection(); notice = "Performance deleted"
    }
    /// Adds a stage only the selected group can see and schedule on.
    func createStage(name: String) async throws -> Stage {
        try requireOnline()
        guard let name = name.nonempty else { throw APIError(code: "validation", message: "Enter a stage name.") }
        let created: Stage = try await repository.execute(try .write(groupPath + "/stages", StageCreateRequest(name: name)))
        stages.removeAll { $0.id == created.id }; stages.append(created)
        stages.sort { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        return created
    }
    func searchArtists(_ query: String) async throws -> [Artist] {
        try await repository.execute(APIRequest("artists", query: ["q": query]))
    }
    /// The artist with this name, created if no artist has it yet.
    func findOrCreateArtist(name: String) async throws -> Artist {
        try requireOnline()
        guard let name = name.nonempty else { throw APIError(code: "validation", message: "Enter an artist name.") }
        let artist: Artist = try await repository.execute(try .write("artists", ArtistCreateRequest(name: name)))
        artistNames[artist.id] = artist.name
        return artist
    }
    func generate(aiText: String? = nil, objective: ScheduleObjective? = nil) async throws {
        try requireOnline()
        guard let groupID = selectedGroupID else { throw APIError(code: "group", message: "Choose a group before generating schedules.") }
        let context = currentOptionsContext
        let request: APIRequest
        if let aiText {
            request = try .write(groupPath + "/ai/suggest-schedules", NaturalLanguageRequest(text: aiText, walkingMinutes: context.walkingMinutes))
        } else {
            request = try .write(groupPath + "/schedule-options/generate",
                                 ScheduleGenerationRequest(objective: objective, walkingMinutes: context.walkingMinutes))
        }
        let result: ScheduleGenerationResponse = try await repository.execute(request)
        guard selectedGroupID == groupID, !offline else { throw CancellationError() }
        options = result.options
        optionDiagnostics = result.diagnostics ?? []
        optionObjective = objective
        optionsContext = context
        if context == currentOptionsContext { preferenceConfirmation = nil }
    }
    func apply(_ option: ScheduleOption) async throws {
        try requireOnline()
        guard !optionsAreStale else {
            throw APIError(code: "409", message: "Planning inputs changed. Regenerate options before applying a plan.")
        }
        let context = optionsContext
        let applied: Schedule = try await repository.execute(APIRequest(groupPath + "/schedule-options/\(option.id)/apply", method: "POST"))
        guard selectedGroupID == applied.groupId, !offline else { throw CancellationError() }
        if optionsContext == context {
            optionsContext?.scheduleID = applied.id
            optionsContext?.revision = applied.revision
        }
        try await loadSelection(); scope = .group; notice = "Applied to the group plan"
    }
    func createSchedule(name: String) async throws {
        try requireOnline()
        let created: Schedule = try await repository.execute(try .write(groupPath + "/schedules", ScheduleCreateRequest(name: name)))
        let _: Schedule = try await repository.execute(try .write(groupPath + "/schedules/" + created.id, method: "PATCH", ScheduleUpdateRequest(name: nil, isActive: true)))
        try await loadSelection(); scope = .mine; notice = "Empty plan created. Add performances to your personal plan."
    }
    func savePersonal(_ items: [ScheduleItem], scheduleID: String? = nil) async throws {
        try requireOnline()
        guard let active = activeSchedule, let user else { throw APIError(code: "plan", message: "Create or apply an active group plan first.") }
        guard (scheduleID == nil || scheduleID == active.id), items.allSatisfy({ $0.scheduleId == active.id }) else {
            throw APIError(code: "plan", message: "The active schedule changed. Reopen your plan and try again.")
        }
        let previous = Dictionary(uniqueKeysWithValues: personalItems.map { ($0.id, $0) })
        for item in items {
            if let old = previous[item.id], old.itemType != item.itemType || old.performanceId != item.performanceId,
               !old.canReplace(withType: item.itemType, start: item.startTime, end: item.endTime) {
                throw APIError(code: "plan", message: "A replacement involving a performance must overlap the original event.")
            }
        }
        var copies: [String: String] = [:]
        let owned = items.map { item in
            let inherited = item.isInherited == true || item.userId != user.id
            let id = inherited ? UUID().uuidString : item.id
            if id != item.id, previous[item.id] != nil { copies[item.id] = id }
            return ScheduleItem(id: id, scheduleId: active.id, performanceId: item.performanceId, userId: user.id, itemType: item.itemType, startTime: item.startTime, endTime: item.endTime,
                                breakName: item.breakName, breakLocation: item.breakLocation, marker: item.marker)
        }
        personalItems = try await repository.execute(try .write(
            groupPath + "/personal-schedule", method: "PATCH",
            PersonalScheduleRequest(items: owned, scheduleId: active.id, copiedItemIds: copies)
        ))
        scope = .mine; notice = "Saved to your plan. Group schedule unchanged."
    }
    func saveGroup(_ items: [ScheduleItem], scheduleID: String, expectedRevision: Int,
                   allowWalkingConflicts: Bool, walkingMinutes: Int = 15) async throws {
        try requireOnline()
        guard isOrganizer, let groupID = selectedGroupID else {
            throw APIError(code: "403", message: "Only the group organizer can edit the group plan.")
        }
        guard activeSchedule?.id == scheduleID else {
            throw APIError(code: "409", message: "The active plan changed. Reload and review the latest group plan.")
        }
        let path = "groups/\(groupID)"
        let body = GroupAgendaRequest(
            expectedRevision: expectedRevision,
            items: items.filter { $0.itemType == "performance" || $0.itemType == "break" }.map(GroupAgendaRequest.Item.init),
            allowWalkingConflicts: allowWalkingConflicts, walkingMinutes: walkingMinutes
        )
        let updated: Schedule = try await repository.execute(try .write(path + "/schedules/" + scheduleID + "/agenda", method: "PATCH", body))
        guard !offline, selectedGroupID == groupID, activeSchedule?.id == scheduleID,
              let index = schedules.firstIndex(where: { $0.id == updated.id }) else { return }
        schedules[index] = updated
        do {
            let personal: [ScheduleItem] = try await repository.execute(APIRequest(path + "/personal-schedule"))
            guard !offline, selectedGroupID == groupID, activeSchedule?.id == scheduleID else { return }
            personalItems = personal
            notice = "Group plan saved."
        } catch {
            guard !offline, selectedGroupID == groupID, activeSchedule?.id == scheduleID else { return }
            notice = "Group plan saved. Refresh to update your personal plan."
        }
    }

    func groupHistory(scheduleID: String? = nil) async throws -> [PersonalScheduleRevision] {
        try requireOnline()
        guard let id = scheduleID ?? activeSchedule?.id else { return [] }
        return try await repository.execute(APIRequest(groupPath + "/schedules/" + id + "/history"))
    }

    func personalHistory() async throws -> [PersonalScheduleRevision] {
        try requireOnline()
        return try await repository.execute(APIRequest(groupPath + "/personal-schedule/history"))
    }
    func item(for performance: Performance) -> ScheduleItem {
        ScheduleItem(id: UUID().uuidString, scheduleId: activeSchedule?.id ?? "", performanceId: performance.id, userId: user?.id, itemType: "performance", startTime: performance.startTime, endTime: performance.endTime)
    }
    func parse(_ text: String) async throws -> ParsedConstraintResponse {
        try requireOnline(); return try await repository.execute(try .write(groupPath + "/ai/parse-request", NaturalLanguageRequest(text: text)))
    }
    func saveConstraints(_ inputs: [ConstraintCreateRequest]) async throws {
        try requireOnline()
        for input in inputs { let saved: SchedulingConstraint = try await repository.execute(try .write(groupPath + "/constraints", input)); constraints.append(saved) }
        notice = "Planning inputs saved. Your plan has not changed."
    }
    func deleteConstraint(_ constraint: SchedulingConstraint) async throws {
        try requireOnline(); let _: EmptyResponse = try await repository.execute(APIRequest(groupPath + "/constraints/" + constraint.id, method: "DELETE")); constraints.removeAll { $0.id == constraint.id }
    }
    func saveMeetup(existing: Meetup?, location: String, date: Date, title: String? = nil,
                    marker: MapMarker? = nil, changesMarker: Bool = false) async throws {
        try requireOnline()
        let result: Meetup
        if let existing {
            let proposal: MeetupChangeProposal = try await repository.execute(try .write(groupPath + "/meetups/\(existing.id)/proposals", MeetupProposalCreateRequest(location: location, meetupTime: FestivalClock.iso(date), marker: marker, changesMarker: changesMarker)))
            meetupProposals.removeAll { $0.id == proposal.id }; meetupProposals.append(proposal)
            if proposal.status == "accepted" { try await refreshMeetupState() }
            notice = proposal.status == "accepted" ? "Everyone accepted. Meetup updated." : "Change proposed. The current meetup stays in place until everyone accepts."
        } else {
            result = try await repository.execute(try .write(groupPath + "/meetups", MeetupCreateRequest(marker: marker, title: title, location: location, meetupTime: FestivalClock.iso(date))))
            meetups.append(result); notice = "Meetup shared with the group"
        }
    }
    func refreshMeetupState() async throws {
        try requireOnline()
        async let proposed: [MeetupChangeProposal] = repository.execute(APIRequest(groupPath + "/meetup-proposals"))
        async let current: [Meetup] = repository.execute(APIRequest(groupPath + "/meetups"))
        let (proposals, meetups) = try await (proposed, current)
        meetupReplies = currentReplies(for: meetups)
        self.meetupProposals = proposals; self.meetups = meetups
    }
    private func currentReplies(for updated: [Meetup]) -> [String: String] {
        let previous = Dictionary(uniqueKeysWithValues: meetups.map { ($0.id, $0) })
        return updated.reduce(into: [:]) { replies, meetup in
            guard meetup.status == "planned" else { return }
            if let response = meetup.myResponse {
                replies[meetup.id] = response
            } else if meetup.acceptedCount == nil, let old = previous[meetup.id],
                      old.location == meetup.location, old.meetupTime == meetup.meetupTime, old.marker == meetup.marker {
                replies[meetup.id] = meetupReplies[meetup.id]
            }
        }
    }
    func respondToProposal(_ proposal: MeetupChangeProposal, accept: Bool, note: String? = nil) async throws {
        try requireOnline()
        let result: MeetupChangeProposal = try await repository.execute(try .write(groupPath + "/meetup-proposals/\(proposal.id)/respond", MeetupProposalResponseRequest(response: accept ? "accepted" : "rejected", note: note?.nonempty)))
        meetupProposals.removeAll { $0.id == result.id }; meetupProposals.append(result)
        // Read the persisted current meetup after voting; never apply a local guess.
        meetups = try await repository.execute(APIRequest(groupPath + "/meetups"))
        if result.status == "accepted" { meetupReplies.removeValue(forKey: result.meetupId) }
        meetupReplies = currentReplies(for: meetups)
        notice = result.status == "rejected" ? "Proposal rejected. Original meetup kept." : result.status == "accepted" ? "Everyone accepted. Meetup updated." : "Your acceptance was saved. Waiting for the group."
    }
    func respond(_ meetup: Meetup, response: String) async throws {
        try requireOnline()
        let result: MeetupResponse = try await repository.execute(try .write(groupPath + "/meetups/\(meetup.id)/respond", MeetupResponseRequest(response: response)))
        guard selectedGroupID == meetup.groupId, user?.id == result.userId, !offline else { return }
        let response = result.response
        if let index = meetups.firstIndex(where: { $0.id == meetup.id }) {
            let previous = meetupReplies[meetup.id]
            if let count = meetups[index].acceptedCount {
                meetups[index].acceptedCount = max(0, count + (response == "yes" ? 1 : 0) - (previous == "yes" ? 1 : 0))
            }
            meetups[index].myResponse = response
            meetups[index].memberResponses?[result.userId] = response
        }
        meetupReplies[meetup.id] = response
        notice = "Your reply was saved"
    }
    func festivalMap(festivalID: String, revision: String? = nil) async throws -> FestivalMap? {
        if offline {
            guard let id = revision ?? savedCurrentMapID else { return nil }
            guard let map = savedMaps.first(where: { $0.festivalId == festivalID && $0.id == id }) else {
                throw APIError(code: "saved_map_missing", message: "This image is missing from the saved schedule.")
            }
            return map
        }
        return try await repository.festivalMap(festivalID: festivalID, revision: revision)
    }

    func updateFestivalLocation(_ draft: FestivalLocationDraft, for festival: Festival) async throws {
        try requireOnline()
        guard draft.edited else { return }
        guard let user, festival.createdBy == user.id else {
            throw APIError(code: "403", message: "Only the festival creator can edit its location.")
        }
        guard let location = try draft.locationForEdit() else { return }
        let request = FestivalUpdateRequest(location: location)
        let updated: Festival = try await repository.execute(try .write("festivals/" + festival.id, method: "PATCH", request))
        guard self.user?.id == user.id, !offline else { return }
        if let index = festivals.firstIndex(where: { $0.id == updated.id }) { festivals[index] = updated }
        notice = "Festival location saved."
    }

    func uploadFestivalMap(festivalID: String, upload: MapImageUpload) async throws {
        try requireOnline()
        try await repository.uploadFestivalMap(festivalID: festivalID, upload: upload)
    }

    func saveOffline() async throws {
        try requireOnline()
        guard let user else { return }
        let groupID = selectedGroupID
        let festivalID = festival?.id
        if groupID != nil { try await loadSelection() }
        let savedSchedules = schedules
        let savedPersonalItems = personalItems
        let savedMeetups = meetups
        let savedBreaks = groupItems + savedPersonalItems
        var currentMapID: String?
        var maps: [FestivalMap] = []
        var mapError: Error?
        do {
            if let festivalID {
                let current = try await repository.festivalMap(festivalID: festivalID, revision: nil)
                currentMapID = current?.id
                maps = try await mapsForSnapshot(festivalID: festivalID, current: current, meetups: savedMeetups, breaks: savedBreaks)
            }
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as APIError where error.code == "401" || error.code == "403" {
            throw error
        } catch {
            mapError = error
            currentMapID = nil
        }
        guard self.user?.id == user.id, selectedGroupID == groupID, festival?.id == festivalID, !offline else {
            throw APIError(code: "snapshot_selection", message: "Your festival selection changed. Save again from the current plan.")
        }

        if let mapError,
           let previous = try? JSONDecoder().decode(SavedFestival.self, from: Data(contentsOf: cacheURL)),
           previous.user.id == user.id, previous.maps?.contains(where: { $0.decodedImage() != nil }) == true {
            throw APIError(code: "offline_map", message: "Couldn’t update the saved map. Your previous saved copy is still available. \(mapError.localizedDescription)")
        }

        let snapshot = SavedFestival(savedAt: Date(), user: user, festivals: festivals, groups: groups,
                                     selectedGroupID: groupID, performances: performances, preferences: preferences,
                                     members: members, schedules: savedSchedules, personalItems: savedPersonalItems, meetups: savedMeetups,
                                     meetupProposals: meetupProposals, browsingFestivalID: festivalID,
                                     currentMapID: currentMapID, maps: maps,
                                     meetupReplies: currentReplies(for: savedMeetups), artistNames: artistNames, stageNames: stageNames, userNames: userNames)
        try FileManager.default.createDirectory(at: cacheURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let data = try JSONEncoder().encode(snapshot)
        try data.write(to: cacheURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        guard try Data(contentsOf: cacheURL) == data else {
            throw APIError(code: "snapshot_write", message: "The saved copy could not be verified.")
        }
        var url = cacheURL
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        savedAt = snapshot.savedAt
        if let mapError {
            notice = "Plan saved. Offline map unavailable. \(mapError.localizedDescription)"
        } else {
            notice = maps.isEmpty ? "Plan and lineup saved. No festival map was uploaded." : "Plan, reunion map and pinned locations saved on this phone."
        }
    }

    private func mapsForSnapshot(festivalID: String, current: FestivalMap?, meetups: [Meetup], breaks: [ScheduleItem]) async throws -> [FestivalMap] {
        var maps = current.map { [$0] } ?? []
        let meetupRevisions = meetups.filter { $0.status != "cancelled" }.compactMap { $0.marker?.mapId }
        let breakRevisions = breaks.filter { $0.itemType == "break" }.compactMap { $0.marker?.mapId }
        let revisions = Set(meetupRevisions + breakRevisions)
        for revision in revisions.sorted() where revision != current?.id {
            guard let map = try await repository.festivalMap(festivalID: festivalID, revision: revision) else {
                throw APIError(code: "map_revision", message: "A saved location’s map revision is unavailable.")
            }
            maps.append(map)
        }
        return maps
    }

    func openSavedCopy() throws {
        let s = try JSONDecoder().decode(SavedFestival.self, from: Data(contentsOf: cacheURL))
        guard user == nil || user?.id == s.user.id else {
            throw APIError(code: "snapshot_owner", message: "This saved copy belongs to a different account.")
        }
        savedMaps = s.maps ?? []
        clearOptionResults()
        savedCurrentMapID = s.currentMapID
        browsingFestivalID = s.browsingFestivalID
        meetupReplies = s.meetupReplies ?? [:]
        user = s.user; festivals = s.festivals; groups = s.groups; selectedGroupID = s.selectedGroupID; performances = s.performances; preferences = s.preferences; members = s.members; schedules = s.schedules; personalItems = s.personalItems; meetups = s.meetups; meetupProposals = s.meetupProposals ?? []; artistNames = s.artistNames; stageNames = s.stageNames; userNames = s.userNames; savedAt = s.savedAt; offline = true; errorMessage = nil
    }
    func observeConnectivity() {
        guard !isDemo, monitor == nil else { return }
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { [weak self] path in
            let connected = path.status == .satisfied
            Task { @MainActor [weak self] in
                guard let self, !connected, self.user != nil, !self.offline else { return }
                if self.hasSavedCopy { do { try self.openSavedCopy() } catch { self.offline = true; self.errorMessage = error.localizedDescription } }
                else { self.offline = true; self.notice = "No connection. Save a copy when you reconnect for offline access." }
            }
        }
        monitor.start(queue: DispatchQueue(label: "edu.umich.setsync.connectivity"))
        self.monitor = monitor
    }
    func resetDemo(_ scenario: DemoScenario) async throws {
        guard let mock = repository as? MockRepository else { return }
        await mock.reset(scenario)
        clearSelection(); selectedGroupID = nil
        try await refresh(); notice = "Demo starting point: \(scenario.rawValue)"
    }
    func reconnect() async throws {
        if !authenticated { user = nil; offline = false; notice = "Sign in to refresh your saved festival."; return }
        offline = false
        do { try await refresh() } catch { offline = true; throw error }
    }
    nonisolated static func issues(items: [ScheduleItem], performances: [Performance], walkMinutes: Int) -> [TimingIssue] {
        let sorted = items.sorted { FestivalClock.before($0.startTime, $1.startTime) }
        var issues: [TimingIssue] = []
        for (index, first) in sorted.enumerated() {
            guard let end = FestivalClock.date(first.endTime) else { continue }
            for second in sorted.dropFirst(index + 1) {
                guard let start = FestivalClock.date(second.startTime) else { continue }
                if start >= end { break }
                issues.append(TimingIssue(first: first, second: second, overlap: true, availableMinutes: Int(start.timeIntervalSince(end) / 60), walkMinutes: 0))
            }
        }
        let breaks = sorted.compactMap { item -> (start: Date, end: Date)? in
            guard item.itemType == "break", let start = FestivalClock.date(item.startTime),
                  let end = FestivalClock.date(item.endTime), start < end else { return nil }
            return (start, end)
        }
        let staged = sorted.compactMap { item in
            performances.first { $0.id == item.performanceId }.map { (item, $0.stageId) }
        }
        for ((first, firstStage), (second, secondStage)) in zip(staged, staged.dropFirst()) {
            guard firstStage != secondStage,
                  let end = FestivalClock.date(first.endTime), let start = FestivalClock.date(second.startTime),
                  start >= end else { continue }
            var occupied = 0.0
            var countedUntil = end
            for rest in breaks {
                let restStart = max(end, rest.start, countedUntil)
                let restEnd = min(start, rest.end)
                guard restStart < restEnd else { continue }
                occupied += restEnd.timeIntervalSince(restStart)
                countedUntil = restEnd
            }
            let gap = Int(max(0, start.timeIntervalSince(end) - occupied) / 60)
            if gap < walkMinutes {
                issues.append(TimingIssue(first: first, second: second, overlap: false, availableMinutes: gap, walkMinutes: walkMinutes))
            }
        }
        return issues
    }
}
