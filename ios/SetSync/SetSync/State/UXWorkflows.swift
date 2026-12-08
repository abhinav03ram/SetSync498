import Foundation
import Observation

struct PreferenceConfirmation: Identifiable {
    let id = UUID()
    let groupID: String
    let userID: String
    let artistID: String
    let previous: Priority?
    let current: Priority?
}

/// One user action persists reviewed inputs and generates options. Retry resumes
/// after the last successful write because the REST contract has no batch transaction.
@MainActor @Observable
final class ReviewedRequestWorkflow {
    private(set) var submitted: [ConstraintCreateRequest]?
    private(set) var savedCount = 0
    private var groupID: String?
    private var savedIDs: [String] = []
    private(set) var generated = false
    var started: Bool { submitted != nil }
    func generate(store: AppStore, inputs: [ConstraintCreateRequest], objective: ScheduleObjective? = nil) async throws {
        try store.requireOnline()
        if submitted == nil {
            guard !inputs.isEmpty, let selected = store.selectedGroupID else { throw APIError(code: "request", message: "Review a request for your group first.") }
            submitted = inputs; groupID = selected
        }
        guard groupID == store.selectedGroupID else { throw APIError(code: "group", message: "The selected group changed. Reopen the request for this group.") }
        guard let submitted else { return }
        while savedCount < submitted.count {
            try await store.saveConstraints([submitted[savedCount]])
            if let saved = store.constraints.last { savedIDs.append(saved.id) }
            savedCount += 1
        }
        try await store.generate(objective: objective)
        generated = true
        store.notice = nil
    }
    func editInputs(store: AppStore) async throws {
        try store.requireOnline()
        guard groupID == store.selectedGroupID else { throw APIError(code: "group", message: "Reopen this request in its original group.") }
        // Remove only this workflow's saved inputs, newest first. If a delete
        // fails, savedCount still describes a persisted prefix for safe retry.
        while let id = savedIDs.last {
            if let constraint = store.constraints.first(where: { $0.id == id }) { try await store.deleteConstraint(constraint) }
            savedIDs.removeLast(); savedCount = max(0, savedCount - 1)
        }
        submitted = nil; groupID = nil; generated = false
    }
}

struct OptionPager {
    private(set) var index = 0
    mutating func previous() { index = max(0, index - 1) }
    mutating func next(count: Int) { index = min(max(0, count - 1), index + 1) }
    mutating func reset() { index = 0 }
}

/// Stages additions/removals locally until one Confirm changes action.
/// Successfully completed operations are removed from the draft on partial failure.
@MainActor @Observable
final class MemberChangesDraft: Identifiable {
    /// Lowercased emails of people to invite when the organizer confirms.
    var invitationEmails: Set<String> = []
    var removalIDs: Set<String> = []
    let groupID: String
    init(groupID: String, initialRemoval: String? = nil) {
        self.groupID = groupID
        if let initialRemoval { removalIDs.insert(initialRemoval) }
    }
    var hasChanges: Bool { !invitationEmails.isEmpty || !removalIDs.isEmpty }
    func confirm(store: AppStore) async throws {
        try store.requireOnline()
        guard store.selectedGroupID == groupID else { throw APIError(code: "group", message: "The selected group changed. Reopen its member editor.") }
        guard store.isOrganizer || (removalIDs.isEmpty && invitationEmails.isEmpty) else { throw APIError(code: "permission", message: "Only the organizer can invite or remove members.") }
        guard !removalIDs.contains(store.user?.id ?? ""), !removalIDs.contains(store.group?.creatorId ?? "") else { throw APIError(code: "permission", message: "The organizer cannot be removed from this screen.") }
        // Remove each email once sent, so a retry after a failure skips the ones that worked.
        for email in invitationEmails.sorted() {
            try await store.invite(emails: [email]); invitationEmails.remove(email)
        }
        for id in removalIDs.sorted() {
            try await store.removeMember(id); removalIDs.remove(id)
        }
        store.notice = "Member changes confirmed"
    }
}
