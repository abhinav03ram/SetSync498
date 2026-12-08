import Foundation
import XCTest
@testable import SetSync

/// Run the online phase with an isolated backend on port 18724, stop that backend,
/// and run the offline phase on the same simulator with parallel testing disabled.
final class LiveReunionMapTests: XCTestCase {
    private let baseURL = URL(string: "http://127.0.0.1:18724/api/v1/")!
    private var snapshot: URL {
        URL.applicationSupportDirectory.appendingPathComponent("SetSyncTests/reunion-live.json")
    }

    @MainActor func testOnlinePreparation() async throws {
        guard await backendReachable() else { throw XCTSkip("Start the isolated live backend on port 18724 for this test.") }

        let client = APIClient(configuration: .init(baseURL: baseURL))
        let store = AppStore(repository: APIRepository(client: client), cacheURL: snapshot)
        let friend = AppStore(repository: APIRepository(client: APIClient(configuration: .init(baseURL: baseURL))))
        let key = UUID().uuidString
        let friendEmail = "friend-\(key)@example.com"
        try await store.authenticate(email: "editor-\(key)@example.com", password: "offline-test", name: "Festival Editor")
        try await friend.authenticate(email: friendEmail, password: "offline-test", name: "Group Member")
        let festival: Festival = try await client.execute(try .write("festivals", FestivalCreateRequest(
            name: "Reunion Map Integration Festival", location: nil, startDate: nil, endDate: nil, timezone: "America/Detroit"
        )))
        store.festivals.append(festival)
        let upload = try MapImageUpload(XCTUnwrap(DemoFixture.sampleMap.data))
        try await store.uploadFestivalMap(festivalID: festival.id, upload: upload)
        let downloaded = try await store.festivalMap(festivalID: festival.id)
        let map = try XCTUnwrap(downloaded)
        XCTAssertEqual(map.data, upload.data)
        try await store.createGroup(name: "Reunion Test Crew", festivalID: festival.id)
        try await store.invite(emails: [friendEmail])
        try await friend.refresh()
        let invitation = try XCTUnwrap(friend.invitations.first { $0.groupId == store.selectedGroupID })
        try await friend.respondInvitation(invitation, accept: true)
        try await store.createSchedule(name: "Reunion Test Plan")

        let dinner = try XCTUnwrap(FestivalClock.date("2026-11-14T20:00:00-05:00"))
        let late = try XCTUnwrap(FestivalClock.date("2026-11-15T00:20:00-05:00"))
        let initial = MapMarker(mapId: map.id, x: 0.30, y: 0.55)
        let moved = MapMarker(mapId: map.id, x: 0.40, y: 0.55)
        let second = MapMarker(mapId: map.id, x: 0.80, y: 0.24)
        try await store.saveMeetup(existing: nil, location: "Fountain east", date: dinner, title: "Dinner Reunion", marker: initial)
        try await store.saveMeetup(existing: nil, location: "Main Stage gate", date: late, title: "Closing Meetup", marker: second)
        let current = try XCTUnwrap(store.meetups.first { $0.title == "Dinner Reunion" })
        try await store.saveMeetup(existing: current, location: current.location, date: dinner, marker: moved, changesMarker: true)
        XCTAssertEqual(store.meetupProposals.last?.status, "pending")
        XCTAssertEqual(store.meetups.first { $0.id == current.id }?.marker, initial)
        try await friend.refreshMeetupState()
        try await friend.respondToProposal(XCTUnwrap(friend.meetupProposals.last), accept: true)
        try await store.refreshMeetupState()
        XCTAssertEqual(store.meetupProposals.last?.status, "accepted")
        XCTAssertEqual(store.meetups.first { $0.id == current.id }?.marker, moved)
        try await editAgenda(store: store, friend: friend, map: map)
        try await store.saveOffline()
        XCTAssertTrue(store.notice?.contains("reunion map") == true)
    }

    @MainActor private func editAgenda(store: AppStore, friend: AppStore, map: FestivalMap) async throws {
        let schedule = try XCTUnwrap(store.activeSchedule)
        let revision = schedule.revision ?? 0
        let stage = try await store.createStage(name: "Test Main Stage")
        let artist = try await store.findOrCreateArtist(name: "Integration Set")
        let officialStart = try XCTUnwrap(FestivalClock.date("2026-11-14T18:00:00-05:00"))
        let officialEnd = officialStart.addingTimeInterval(3600)
        try await store.savePerformance(existing: nil, artistID: artist.id, stageID: stage.id,
                                        start: officialStart, end: officialEnd)
        let performance = try XCTUnwrap(store.performances.first { $0.artistId == artist.id })
        let full = store.item(for: performance)
        let partial = full.attending(from: FestivalClock.iso(officialStart.addingTimeInterval(15 * 60)),
                                      until: FestivalClock.iso(officialStart.addingTimeInterval(30 * 60)))
        let rest = ScheduleItem(id: UUID().uuidString, scheduleId: schedule.id, performanceId: nil,
                                userId: nil, itemType: "break", startTime: FestivalClock.iso(officialEnd),
                                endTime: FestivalClock.iso(officialEnd.addingTimeInterval(30 * 60)),
                                breakName: "Dinner", breakLocation: "Food court",
                                marker: .init(mapId: map.id, x: 0.3, y: 0.7))
        try await store.saveGroup([full, rest], scheduleID: schedule.id, expectedRevision: revision,
                                  allowWalkingConflicts: false)
        let afterFirstSave = try XCTUnwrap(store.activeSchedule?.revision)
        try await friend.refresh()
        XCTAssertEqual(friend.personalItems.count, 2)
        try await friend.savePersonal([])
        do {
            let body = GroupAgendaRequest(expectedRevision: afterFirstSave, items: [],
                                          allowWalkingConflicts: false, walkingMinutes: 15)
            let _: Schedule = try await friend.repository.execute(try .write(
                friend.groupPath + "/schedules/" + schedule.id + "/agenda", method: "PATCH", body
            ))
            XCTFail("An ordinary member bypassed organizer authorization")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "403")
        }
        try await store.saveGroup([partial, rest], scheduleID: schedule.id, expectedRevision: afterFirstSave,
                                  allowWalkingConflicts: false)
        do {
            try await store.saveGroup([full, rest], scheduleID: schedule.id, expectedRevision: afterFirstSave,
                                      allowWalkingConflicts: false)
            XCTFail("A stale editor overwrote the plan")
        } catch let error as APIError {
            XCTAssertEqual(error.code, "409")
        }
        try await friend.refresh()
        XCTAssertTrue(friend.personalItems.isEmpty)
        try await store.refresh()
        let saved = try XCTUnwrap(store.personalItems.first { $0.performanceId == performance.id })
        XCTAssertEqual(FestivalClock.date(saved.startTime), FestivalClock.date(partial.startTime))
        XCTAssertEqual(FestivalClock.date(saved.endTime), FestivalClock.date(partial.endTime))
        XCTAssertEqual(store.performances.first { $0.id == performance.id }?.endTime, performance.endTime)
        let history = try await friend.groupHistory()
        XCTAssertEqual(history.count, 2)
        XCTAssertEqual(history.first?.userId, store.user?.id)
        XCTAssertEqual(store.meetups.count, 2)
    }

    @MainActor func testOfflineReopenAfterBackendStops() async throws {
        guard FileManager.default.fileExists(atPath: snapshot.path) else {
            throw XCTSkip("Run the online preparation on this simulator first.")
        }
        guard !(await backendReachable()) else { throw XCTSkip("Stop the integration backend before running the offline phase.") }
        let store = AppStore(repository: APIRepository(client: APIClient(configuration: .init(baseURL: baseURL))), cacheURL: snapshot)
        defer { try? FileManager.default.removeItem(at: snapshot) }
        try store.openSavedCopy()
        XCTAssertTrue(store.offline)
        XCTAssertFalse(store.writable)
        XCTAssertEqual(store.activeSchedule?.name, "Reunion Test Plan")
        let attendance = try XCTUnwrap(store.groupItems.first { $0.itemType == "performance" })
        XCTAssertEqual(FestivalClock.date(attendance.startTime), FestivalClock.date("2026-11-14T18:15:00-05:00"))
        XCTAssertEqual(FestivalClock.date(attendance.endTime), FestivalClock.date("2026-11-14T18:30:00-05:00"))
        XCTAssertEqual(store.personalItems.first { $0.itemType == "performance" }, attendance)
        let breakItem = try XCTUnwrap(store.groupItems.first { $0.itemType == "break" })
        XCTAssertEqual(breakItem.breakName, "Dinner")
        let agenda = ScheduleAgendaDay.build(items: store.groupItems, meetups: store.meetups, groupID: store.selectedGroupID)
        XCTAssertEqual(agenda.flatMap(\.items).map(\.time).compactMap(FestivalClock.date).count, 4)
        let festivalID = try XCTUnwrap(store.festival?.id)
        let downloaded = try await store.festivalMap(festivalID: festivalID)
        let map = try XCTUnwrap(downloaded)
        XCTAssertNotNil(map.decodedImage())
        XCTAssertEqual(breakItem.marker, .init(mapId: map.id, x: 0.3, y: 0.7))
        XCTAssertEqual(map.data, DemoFixture.sampleMap.data)
        XCTAssertEqual(store.meetups.map(\.title), ["Dinner Reunion", "Closing Meetup"])
        XCTAssertEqual(store.meetups.map(\.location), ["Fountain east", "Main Stage gate"])
        XCTAssertEqual(store.meetups.map(\.marker), [
            MapMarker(mapId: map.id, x: 0.40, y: 0.55), MapMarker(mapId: map.id, x: 0.80, y: 0.24)
        ])
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = FestivalClock.zone
        let starts = try store.meetups.map { try XCTUnwrap(FestivalClock.date($0.meetupTime)) }
        XCTAssertEqual(starts.map { calendar.component(.hour, from: $0) }, [20, 0])
        XCTAssertEqual(starts.map { calendar.component(.minute, from: $0) }, [0, 20])
        XCTAssertEqual(store.meetups.map { FestivalClock.dayKey($0.meetupTime) }, ["2026-11-14", "2026-11-15"])
    }

    @MainActor private func backendReachable() async -> Bool {
        let request = URLRequest(url: baseURL.appendingPathComponent("health"), timeoutInterval: 2)
        let response = try? await URLSession.shared.data(for: request).1 as? HTTPURLResponse
        return response?.statusCode == 200
    }
}
