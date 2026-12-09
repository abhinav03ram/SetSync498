import XCTest
@testable import SetSync

private actor FailingWorkflowRepository: SetSyncRepository {
    nonisolated let isDemo = true
    private let backing = MockRepository()
    private var generationFailures: Int
    private var failingInviteEmail: String?
    private var preferenceFailures: Int
    private(set) var constraintWrites = 0
    init(generationFailures: Int = 0, failingInviteEmail: String? = nil, preferenceFailures: Int = 0) {
        self.generationFailures = generationFailures; self.failingInviteEmail = failingInviteEmail; self.preferenceFailures = preferenceFailures
    }
    func setToken(_ token: String?) async { await backing.setToken(token) }
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T {
        if request.path.hasSuffix("schedule-options/generate"), generationFailures > 0 {
            generationFailures -= 1; throw APIError(code: "503", message: "Try generating again")
        }
        if request.path.hasSuffix("/invitations"), request.method == "POST", let body = request.body {
            let invite = try APIClient.decoder().decode(InvitationCreateRequest.self, from: body)
            if invite.email == failingInviteEmail { failingInviteEmail = nil; throw APIError(code: "503", message: "Invite temporarily unavailable") }
        }
        if request.path.contains("/preferences/"), request.method == "PUT", preferenceFailures > 0 {
            preferenceFailures -= 1; throw APIError(code: "503", message: "Preference not saved")
        }
        let result: T = try await backing.execute(request)
        if request.path.hasSuffix("/constraints"), request.method == "POST" { constraintWrites += 1 }
        return result
    }
}

final class UXWorkflowTests: XCTestCase {
    @MainActor func testPreferenceConfirmationAppearsAfterSaveAndUndoRestoresUnrated() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let nova = DemoFixture.id(30)
        XCTAssertNil(store.priority(nova)); XCTAssertNil(store.preferenceConfirmation)
        try await store.changePreference(nova, to: .mustSee)
        let confirmation = try XCTUnwrap(store.preferenceConfirmation)
        XCTAssertEqual(confirmation.current, .mustSee)
        XCTAssertNil(confirmation.previous)
        XCTAssertEqual(store.priority(nova), .mustSee)
        try await store.undoPreference(confirmation)
        XCTAssertNil(store.priority(nova)); XCTAssertNil(store.preferenceConfirmation)
        try await store.loadSelection()
        XCTAssertNil(store.priority(nova))
    }
    @MainActor func testFailedPreferenceWriteDoesNotShowAppliedPopup() async throws {
        let store = AppStore(repository: FailingWorkflowRepository(preferenceFailures: 1)); await store.start()
        do { try await store.changePreference(DemoFixture.id(30), to: .mustSee); XCTFail("Expected a failed write") } catch {}
        XCTAssertNil(store.preferenceConfirmation)
        XCTAssertNil(store.priority(DemoFixture.id(30)))
    }
    @MainActor func testPreferenceUndoCannotOverrideANewerChoice() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let nova = DemoFixture.id(30)
        try await store.changePreference(nova, to: .mustSee)
        let old = try XCTUnwrap(store.preferenceConfirmation)
        try await store.changePreference(nova, to: .skip)
        do { try await store.undoPreference(old); XCTFail("Stale undo must fail") } catch {}
        XCTAssertEqual(store.priority(nova), .skip)
    }
    @MainActor func testReviewedInputsGenerateOptionsInOneActionWithoutApplyingPlan() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let plan = store.activeSchedule?.id
        let parsed = try await store.parse("Dinner for 30 minutes between 6 and 8")
        let workflow = ReviewedRequestWorkflow()
        try await workflow.generate(store: store, inputs: parsed.constraints)
        XCTAssertEqual(workflow.savedCount, parsed.constraints.count)
        XCTAssertEqual(store.options.count, 2)
        XCTAssertEqual(store.activeSchedule?.id, plan)
    }
    @MainActor func testGenerationRetryDoesNotDuplicateSavedInputs() async throws {
        let repository = FailingWorkflowRepository(generationFailures: 1)
        let store = AppStore(repository: repository); await store.start()
        let parsed = try await store.parse("Dinner for 30 minutes")
        let workflow = ReviewedRequestWorkflow()
        do { try await workflow.generate(store: store, inputs: parsed.constraints); XCTFail("Expected generation failure") } catch {}
        XCTAssertEqual(workflow.savedCount, parsed.constraints.count)
        try await workflow.generate(store: store, inputs: parsed.constraints)
        let writes = await repository.constraintWrites
        XCTAssertEqual(writes, parsed.constraints.count)
        XCTAssertEqual(store.options.count, 2)
    }
    func testOptionArrowsStayWithinBoundsAndReset() {
        var pager = OptionPager()
        pager.previous(); XCTAssertEqual(pager.index, 0)
        pager.next(count: 2); XCTAssertEqual(pager.index, 1)
        pager.next(count: 2); XCTAssertEqual(pager.index, 1)
        pager.previous(); XCTAssertEqual(pager.index, 0)
        pager.next(count: 0); XCTAssertEqual(pager.index, 0)
        pager.next(count: 3); pager.reset(); XCTAssertEqual(pager.index, 0)
    }
    @MainActor func testMemberChangesRemainLocalUntilSingleConfirmation() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let daniel = DemoFixture.id(4), friend = DemoFixture.id(2)
        try await store.removeMember(friend)
        let draft = MemberChangesDraft(groupID: DemoFixture.groupID, initialRemoval: daniel)
        draft.invitationEmails.insert("sam@example.com")
        XCTAssertTrue(store.members.contains { $0.userId == daniel })
        XCTAssertTrue(store.sentInvitations.isEmpty)
        draft.removalIDs.remove(daniel)
        XCTAssertTrue(store.members.contains { $0.userId == daniel })
        draft.removalIDs.insert(daniel)
        try await draft.confirm(store: store)
        XCTAssertFalse(store.members.contains { $0.userId == daniel })
        XCTAssertTrue(store.sentInvitations.contains { $0.invitedUserId == friend })
        XCTAssertFalse(draft.hasChanges)
    }
    @MainActor func testPartialMemberConfirmationResumesOnlyRemainingOperations() async throws {
        let repository = FailingWorkflowRepository(failingInviteEmail: "sam@example.com")
        let store = AppStore(repository: repository); await store.start()
        let draft = MemberChangesDraft(groupID: DemoFixture.groupID, initialRemoval: DemoFixture.id(4))
        try await store.removeMember(DemoFixture.id(2))
        try await store.removeMember(DemoFixture.id(3))
        draft.invitationEmails = ["jordan@example.com", "sam@example.com"]
        do { try await draft.confirm(store: store); XCTFail("Expected second invite to fail") } catch {}
        XCTAssertEqual(store.sentInvitations.count, 1)
        XCTAssertEqual(draft.invitationEmails, ["sam@example.com"])
        XCTAssertTrue(store.members.contains { $0.userId == DemoFixture.id(4) })
        try await draft.confirm(store: store)
        XCTAssertEqual(store.sentInvitations.count, 2)
        XCTAssertEqual(Set(store.sentInvitations.map(\.invitedUserId)).count, 2)
        XCTAssertFalse(store.members.contains { $0.userId == DemoFixture.id(4) })
    }
    @MainActor func testOrganizerCannotBeStagedForRemoval() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let draft = MemberChangesDraft(groupID: DemoFixture.groupID, initialRemoval: DemoFixture.userID)
        do { try await draft.confirm(store: store); XCTFail("Organizer removal must fail") } catch {}
        XCTAssertTrue(store.members.contains { $0.userId == DemoFixture.userID })
    }
}

extension UXWorkflowTests {
    @MainActor func testEditingReviewedInputsRemovesOnlyItsSavedConstraints() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        try await store.saveConstraints([ConstraintCreateRequest(userId: store.user?.id, type: "togetherness", parametersJson: "{}")])
        let existing = try XCTUnwrap(store.constraints.first?.id)
        let parsed = try await store.parse("Dinner 30 minutes")
        let workflow = ReviewedRequestWorkflow()
        try await workflow.generate(store: store, inputs: parsed.constraints)
        XCTAssertEqual(store.constraints.count, 1 + parsed.constraints.count)
        try await workflow.editInputs(store: store)
        XCTAssertFalse(workflow.started)
        XCTAssertEqual(workflow.savedCount, 0)
        XCTAssertEqual(store.constraints.map(\.id), [existing])
    }
}
