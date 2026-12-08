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

private actor ScheduleGenerationFixture: SetSyncRepository {
    nonisolated let isDemo = true
    private let backing = MockRepository()
    private var responses: [ScheduleGenerationResponse]
    private var saved: ScheduleGenerationResponse?
    private(set) var requestedObjectives: [String] = []
    private(set) var requestedWalkingMinutes: [Int] = []

    init(responses: [ScheduleGenerationResponse]) {
        self.responses = responses
    }

    func setToken(_ token: String?) async { await backing.setToken(token) }

    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T {
        let groupPath = "groups/\(DemoFixture.groupID)"
        if [groupPath + "/schedule-options/generate", groupPath + "/ai/suggest-schedules"].contains(request.path) {
            if let body = request.body,
               let json = try JSONSerialization.jsonObject(with: body) as? [String: Any] {
                if let objective = json["objective"] as? String { requestedObjectives.append(objective) }
                if let minutes = json["walking_minutes"] as? Int { requestedWalkingMinutes.append(minutes) }
            }
            saved = responses.removeFirst()
        } else if request.path != groupPath + "/schedule-options"
                    || request.query["include_diagnostics"] != "true" {
            return try await backing.execute(request)
        }
        guard let saved else { return try await backing.execute(request) }
        return try APIClient.decoder().decode(T.self, from: APIClient.encode(saved))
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
    @MainActor func testGenerationKeepsServerOrderAndReplacesResultsWithFeasibilityDiagnostics() async throws {
        let first = ScheduleOption(id: "z", groupId: DemoFixture.groupID, scheduleId: nil, optionType: "balanced", score: 5, detailsJson: "{}")
        let second = ScheduleOption(id: "a", groupId: DemoFixture.groupID, scheduleId: nil, optionType: "max_together", score: 5, detailsJson: "{}")
        let limitation = ScheduleDiagnostic(code: "no_distinct_alternative", message: "Only this plan meets the confirmed requirements.")
        let conflict = ScheduleDiagnostic(code: "break_unplaced", message: "Rest needs 30 minutes. Only 20 minutes are available.", userId: DemoFixture.userID)
        let repository = ScheduleGenerationFixture(responses: [
            ScheduleGenerationResponse(options: [first, second]),
            ScheduleGenerationResponse(options: [first], diagnostics: [limitation]),
            ScheduleGenerationResponse(options: [], diagnostics: [conflict])
        ])
        let store = AppStore(repository: repository); await store.start()
        let active = store.activeSchedule?.id
        let walk = store.walkingMinutes
        let defaults = UserDefaults.standard.object(forKey: "walkingMinutes")
        defer { UserDefaults.standard.set(defaults, forKey: "walkingMinutes") }

        try await store.generate(objective: .maxTogether)
        XCTAssertEqual(store.options.map(\.id), ["z", "a"])
        let requestedObjectives = await repository.requestedObjectives
        XCTAssertEqual(requestedObjectives, ["max_together"])
        try await store.loadSelection()
        XCTAssertEqual(store.options.map(\.id), ["z", "a"])

        try await store.generate()
        XCTAssertEqual(store.options.map(\.id), ["z"])
        XCTAssertEqual(store.optionDiagnostics, [limitation])
        store.walkingMinutes = walk == 10 ? 15 : 10
        XCTAssertTrue(store.optionsAreStale)
        do {
            try await store.apply(first)
            XCTFail("A result with older walking estimates should require regeneration")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "409")
        }
        store.walkingMinutes = walk
        XCTAssertFalse(store.optionsAreStale)
        try await store.saveConstraints([ConstraintCreateRequest(userId: nil, type: "break", parametersJson: "{}")])
        XCTAssertTrue(store.optionsAreStale)

        try await store.generate(aiText: "Prioritize seeing favorites")
        XCTAssertFalse(store.optionsAreStale)
        XCTAssertTrue(store.options.isEmpty)
        XCTAssertEqual(store.optionDiagnostics, [conflict])
        XCTAssertEqual(store.activeSchedule?.id, active)
        try await store.loadSelection()
        XCTAssertEqual(store.optionDiagnostics, [conflict])
        let requestedWalkingMinutes = await repository.requestedWalkingMinutes
        XCTAssertEqual(requestedWalkingMinutes, [walk, walk, walk])
    }

    func testOptionDecodesRankMetricsMemberTradeoffsAndOvernightRest() throws {
        let json = #"""
        {
          "label":"Balanced alternative",
          "metrics":{"stage_changes":2,"must_sees_covered":2,"must_sees_total":3},
          "members":[{"user_id":"me","tradeoffs":["Misses a favorite"]}],
          "items":[
            {"item_type":"break","user_id":"me","start_time":"2026-11-14T23:45:00-05:00",
             "end_time":"2026-11-15T00:15:00-05:00","label":"Dinner","location":"Food court"},
            {"item_type":"meetup","start_time":"2026-11-15T00:15:00-05:00",
             "end_time":"2026-11-15T00:30:00-05:00","label":"Meetup at Fountain"}
          ]
        }
        """#
        let details = try APIClient.decoder().decode(OptionDetails.self, from: Data(json.utf8))
        let alternative = ScheduleOption(id: "alt", groupId: DemoFixture.groupID, scheduleId: nil, optionType: "alternative",
                                         score: 5, detailsJson: json)
        XCTAssertEqual(alternative.displayName(details: details), "Balanced alternative")
        XCTAssertEqual(details.metrics?.stageChanges, 2)
        XCTAssertEqual(details.members.first?.tradeoffs, ["Misses a favorite"])
        let rest = try XCTUnwrap(details.items.first)
        XCTAssertEqual(rest.userId, "me")
        XCTAssertEqual(rest.breakDurationMinutes, 30)
        XCTAssertEqual(rest.breakName, "Dinner")
        XCTAssertEqual(rest.breakLocation, "Food court")
        XCTAssertEqual(details.items.last?.breakName, "Meetup at Fountain")
        XCTAssertNil(details.items.last?.breakDurationMinutes)
    }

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
