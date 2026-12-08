import XCTest
@testable import SetSync

final class MeetupProposalTests: XCTestCase {
    @MainActor func testRejectPersistsAndKeepsMeetupAfterRefresh() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let proposal = try XCTUnwrap(store.meetupProposals.first)
        let original = try XCTUnwrap(store.meetups.first)
        try await store.respondToProposal(proposal, accept: false, note: "Keep the Fountain")
        try await store.refreshMeetupState()
        XCTAssertEqual(store.meetups.first?.location, original.location)
        XCTAssertEqual(store.meetups.first?.meetupTime, original.meetupTime)
        XCTAssertEqual(store.meetupProposals.first?.status, "rejected")
        XCTAssertEqual(store.meetupProposals.first?.votes.first { $0.userId == store.user?.id }?.note, "Keep the Fountain")
    }
    @MainActor func testOneAcceptanceDoesNotImmediatelyMoveMeetup() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let proposal = try XCTUnwrap(store.meetupProposals.first)
        let original = store.meetups.first?.location
        try await store.respondToProposal(proposal, accept: true)
        XCTAssertEqual(store.meetupProposals.first?.status, "pending")
        XCTAssertEqual(store.meetups.first?.location, original)
    }
    @MainActor func testEditingMeetupCreatesProposalInsteadOfPatchingOriginal() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        // Resolve the fixture's pending proposal before proposing another change.
        let incoming = try XCTUnwrap(store.meetupProposals.first)
        try await store.respondToProposal(incoming, accept: false)
        let original = try XCTUnwrap(store.meetups.first)
        try await store.saveMeetup(existing: original, location: "New landmark", date: FestivalClock.date(original.meetupTime)!.addingTimeInterval(900))
        XCTAssertEqual(store.meetups.first?.location, original.location)
        XCTAssertEqual(store.meetupProposals.last?.proposedLocation, "New landmark")
        XCTAssertEqual(store.meetupProposals.last?.status, "pending")
    }
    @MainActor func testOfflineSnapshotStoresProposalAndRejectsVoting() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = dir.appendingPathComponent("snapshot.json")
        let store = AppStore(repository: MockRepository(), cacheURL: url); await store.start()
        try await store.saveOffline(); try store.openSavedCopy()
        XCTAssertFalse(store.meetupProposals.isEmpty)
        do { try await store.respondToProposal(store.meetupProposals[0], accept: false); XCTFail("Offline voting must fail") } catch {}
        XCTAssertEqual(store.meetupProposals[0].status, "pending")
    }
    @MainActor func testAttendanceReplyDoesNotVoteOnProposal() async throws {
        let store = AppStore(repository: MockRepository()); await store.start()
        let meetup = try XCTUnwrap(store.meetups.first)
        try await store.respond(meetup, response: "no")
        try await store.refreshMeetupState()
        XCTAssertEqual(store.meetupProposals.first?.status, "pending")
        XCTAssertEqual(store.meetupProposals.first?.votes.first { $0.userId == store.user?.id }?.response, "pending")
    }
}
