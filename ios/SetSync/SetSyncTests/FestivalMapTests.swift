import CoreGraphics
import Foundation
import XCTest
@testable import SetSync

private actor UnreachableMapRepository: SetSyncRepository {
    nonisolated let isDemo = false
    private var calls = 0
    private let demo: MockRepository?

    init(demo: MockRepository? = nil) { self.demo = demo }
    func setToken(_ token: String?) async {}
    func execute<T: Decodable & Sendable>(_ request: APIRequest) async throws -> T {
        calls += 1
        if let demo { return try await demo.execute(request) }
        throw URLError(.notConnectedToInternet)
    }
    func festivalMap(festivalID: String, revision: String?) async throws -> FestivalMap? {
        calls += 1
        throw URLError(.notConnectedToInternet)
    }
    func requestCount() -> Int { calls }
}

final class FestivalMapTests: XCTestCase {
    func testAspectFitTapAndPinPlacement() throws {
        let cases: [(CGSize, CGSize, CGRect)] = [
            (.init(width: 800, height: 400), .init(width: 300, height: 400), .init(x: 0, y: 125, width: 300, height: 150)),
            (.init(width: 400, height: 800), .init(width: 400, height: 300), .init(x: 125, y: 0, width: 150, height: 300)),
            (.init(width: 800, height: 400), .init(width: 600, height: 400), .init(x: 0, y: 50, width: 600, height: 300))
        ]
        for (image, container, rect) in cases {
            let layout = MapGeometry(image: image, container: container)
            XCTAssertEqual(layout.rect, rect)
            let point = CGPoint(x: rect.minX + rect.width * 0.125, y: rect.minY + rect.height * 0.75)
            let pin = try XCTUnwrap(layout.marker(at: point, mapID: "map"))
            XCTAssertEqual(pin, MapMarker(mapId: "map", x: 0.125, y: 0.75))
            XCTAssertEqual(layout.position(pin), point)
            XCTAssertEqual(layout.marker(at: CGPoint(x: rect.maxX, y: rect.maxY), mapID: "map")?.x, 1)
            XCTAssertNil(layout.marker(at: CGPoint(x: rect.minX - 1, y: rect.midY), mapID: "map"))
        }
    }

    func testMarkerRequestDistinguishesOmittedMoveAndRemove() throws {
        func markerValue(_ request: MeetupProposalCreateRequest) throws -> Any? {
            (try JSONSerialization.jsonObject(with: APIClient.encode(request)) as? [String: Any])?["marker"]
        }
        XCTAssertNil(try markerValue(.init(location: "Entry", meetupTime: nil)))
        XCTAssertTrue(try markerValue(.init(location: nil, meetupTime: nil, changesMarker: true)) is NSNull)
        let marker = MapMarker(mapId: "map", x: 0.2, y: 0.7)
        let object = try markerValue(.init(location: nil, meetupTime: nil, marker: marker, changesMarker: true)) as? [String: Any]
        XCTAssertEqual(object?["map_id"] as? String, "map")
        XCTAssertEqual(object?["x"] as? Double, 0.2)
        XCTAssertEqual(object?["y"] as? Double, 0.7)
    }

    func testImageValidationAndMapCoding() throws {
        let map = DemoFixture.sampleMap
        let data = try XCTUnwrap(map.data)
        XCTAssertEqual(try MapImageUpload(data).contentType, "image/png")
        let copy = try JSONDecoder().decode(FestivalMap.self, from: JSONEncoder().encode(map))
        XCTAssertEqual(copy.data, data)
        XCTAssertEqual(copy.decodedImage()?.width, 800)
        XCTAssertThrowsError(try MapImageUpload(Data("invalid".utf8)))
        XCTAssertThrowsError(try MapImageUpload(data.prefix(30)))
        XCTAssertThrowsError(try MapImageUpload(Data(count: 5 * 1024 * 1024 + 1)))
    }

    @MainActor func testSaveAndReopenMultipleRevisionsWithoutNetwork() async throws {
        let url = temporarySnapshot()
        defer { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
        let online = AppStore(repository: MockRepository(), cacheURL: url)
        await online.start()
        let original = try XCTUnwrap(online.meetups.first)
        let upload = try MapImageUpload(XCTUnwrap(DemoFixture.sampleMap.data))
        try await online.uploadFestivalMap(festivalID: DemoFixture.festivalID, upload: upload)
        let fetched = try await online.festivalMap(festivalID: DemoFixture.festivalID)
        let current = try XCTUnwrap(fetched)
        XCTAssertNotEqual(current.id, original.marker?.mapId)
        let pin = MapMarker(mapId: current.id, x: 0.65, y: 0.2)
        let when = try XCTUnwrap(FestivalClock.date("2026-11-15T00:20:00-05:00"))
        try await online.saveMeetup(existing: nil, location: "Main stage", date: when, title: "Late meetup", marker: pin)
        try await online.respond(original, response: "yes")
        try await online.saveOffline()

        let unreachable = UnreachableMapRepository()
        let reopened = AppStore(repository: unreachable, cacheURL: url)
        try reopened.openSavedCopy()
        XCTAssertTrue(reopened.offline)
        XCTAssertFalse(reopened.writable)
        XCTAssertEqual(reopened.meetupReplies[original.id], "yes")
        XCTAssertEqual(reopened.meetups.count, 2)
        let late = try XCTUnwrap(reopened.meetups.first { $0.title == "Late meetup" })
        XCTAssertEqual(late.marker, pin)
        XCTAssertEqual(late.location, "Main stage")
        XCTAssertEqual(FestivalClock.date(late.meetupTime), when)
        XCTAssertEqual(FestivalClock.zone.identifier, "America/Detroit")
        let latest = try await reopened.festivalMap(festivalID: DemoFixture.festivalID)
        let older = try await reopened.festivalMap(festivalID: DemoFixture.festivalID, revision: original.marker?.mapId)
        XCTAssertEqual(latest?.id, current.id)
        XCTAssertEqual(latest?.data, current.data)
        XCTAssertEqual(older?.id, original.marker?.mapId)
        XCTAssertNotNil(older?.decodedImage())
        let calls = await unreachable.requestCount()
        XCTAssertEqual(calls, 0)
    }

    @MainActor func testLegacyAndCorruptMapRecordsLeaveMeetupsReadable() async throws {
        let url = temporarySnapshot()
        defer { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
        let store = AppStore(repository: MockRepository(), cacheURL: url)
        await store.start()
        try await store.saveOffline()
        let saved = try Data(contentsOf: url)
        var legacy = try XCTUnwrap(JSONSerialization.jsonObject(with: saved) as? [String: Any])
        legacy.removeValue(forKey: "currentMapID")
        legacy.removeValue(forKey: "maps")
        legacy["meetups"] = (legacy["meetups"] as? [[String: Any]])?.map { row in
            row.filter { $0.key != "marker" && $0.key != "title" }
        }
        try JSONSerialization.data(withJSONObject: legacy).write(to: url)
        let unreachable = UnreachableMapRepository()
        let reopened = AppStore(repository: unreachable, cacheURL: url)
        try reopened.openSavedCopy()
        XCTAssertEqual(reopened.meetups.first?.location, store.meetups.first?.location)
        XCTAssertNil(reopened.meetups.first?.marker)
        let missing = try await reopened.festivalMap(festivalID: DemoFixture.festivalID)
        XCTAssertNil(missing)

        var corrupt = try XCTUnwrap(JSONSerialization.jsonObject(with: saved) as? [String: Any])
        var maps = try XCTUnwrap(corrupt["maps"] as? [[String: Any]])
        maps[0]["encodedImage"] = "invalid base64!"
        corrupt["maps"] = maps
        try JSONSerialization.data(withJSONObject: corrupt).write(to: url)
        try reopened.openSavedCopy()
        let corruptMap = try await reopened.festivalMap(festivalID: DemoFixture.festivalID)
        XCTAssertNil(corruptMap?.decodedImage())
        XCTAssertEqual(reopened.meetups.first?.marker?.mapId, DemoFixture.mapID)
    }

    @MainActor func testDownloadFailurePreservesAValidSavedCopy() async throws {
        let url = temporarySnapshot()
        defer { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
        let demo = MockRepository()
        let store = AppStore(repository: demo, cacheURL: url)
        await store.start()
        try await store.saveOffline()
        let good = try Data(contentsOf: url)

        let failing = AppStore(repository: UnreachableMapRepository(demo: demo), cacheURL: url)
        try await failing.authenticate(email: "alex@example.com", password: "demo-password", name: nil)
        do {
            try await failing.saveOffline()
            XCTFail("The map download should have failed")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("previous saved copy"))
        }
        XCTAssertEqual(try Data(contentsOf: url), good)

        try FileManager.default.removeItem(at: url)
        try await failing.saveOffline()
        XCTAssertTrue(failing.notice?.contains("Offline map unavailable") == true)
        try failing.openSavedCopy()
        XCTAssertFalse(failing.meetups.isEmpty)
    }

    @MainActor func testBreakMarkerMoveAndRemovalLeaveSavedRevisionAvailableOffline() async throws {
        let url = temporarySnapshot()
        defer { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }
        let online = AppStore(repository: MockRepository(), cacheURL: url)
        await online.start()
        try await online.createSchedule(name: "Break map")
        let schedule = try XCTUnwrap(online.activeSchedule)
        let upload = try MapImageUpload(XCTUnwrap(DemoFixture.sampleMap.data))
        try await online.uploadFestivalMap(festivalID: DemoFixture.festivalID, upload: upload)
        let breakImage = try await online.festivalMap(festivalID: DemoFixture.festivalID)
        let oldRevision = try XCTUnwrap(breakImage)
        XCTAssertFalse(online.meetups.contains { $0.marker?.mapId == oldRevision.id })
        let oldMarker = MapMarker(mapId: oldRevision.id, x: 0.15, y: 0.65)
        var rest = ScheduleItem(id: UUID().uuidString, scheduleId: schedule.id, performanceId: nil,
                                userId: online.user?.id, itemType: "break",
                                startTime: "2026-11-14T23:00:00Z", endTime: "2026-11-14T23:30:00Z",
                                breakName: "Dinner", breakLocation: "Food court", marker: oldMarker)
        let performance = try XCTUnwrap(online.performances.first { $0.id == DemoFixture.id(40) })
        let attendance = online.item(for: performance).attending(from: DemoFixture.timestamp("17:10"),
                                                                 until: DemoFixture.timestamp("17:25"))
        try await online.savePersonal([attendance, rest])

        try await online.uploadFestivalMap(festivalID: DemoFixture.festivalID, upload: upload)
        let current = try await online.festivalMap(festivalID: DemoFixture.festivalID)
        let currentID = try XCTUnwrap(current?.id)
        XCTAssertNotEqual(oldRevision.id, currentID)
        try await online.saveOffline()

        rest.marker = MapMarker(mapId: currentID, x: 0.5, y: 0.75)
        try await online.savePersonal([attendance, rest])
        try await online.refresh()
        XCTAssertEqual(online.personalItems.first(where: { $0.id == rest.id })?.marker, rest.marker)
        rest.marker = nil
        try await online.savePersonal([attendance, rest])
        try await online.refresh()
        XCTAssertEqual(online.personalItems.first(where: { $0.id == rest.id })?.breakName, "Dinner")
        XCTAssertNil(online.personalItems.first(where: { $0.id == rest.id })?.marker)

        let unreachable = UnreachableMapRepository()
        let reopened = AppStore(repository: unreachable, cacheURL: url)
        try reopened.openSavedCopy()
        XCTAssertFalse(reopened.writable)
        XCTAssertEqual(reopened.personalItems.first(where: { $0.id == rest.id })?.marker, oldMarker)
        XCTAssertEqual(reopened.personalItems.first(where: { $0.id == attendance.id })?.startTime, attendance.startTime)
        XCTAssertEqual(reopened.personalItems.first(where: { $0.id == attendance.id })?.endTime, attendance.endTime)
        let meetup = try XCTUnwrap(reopened.meetups.first)
        let agenda = ScheduleAgendaDay.build(items: reopened.personalItems, meetups: reopened.meetups,
                                            groupID: reopened.selectedGroupID)
        XCTAssertEqual(agenda.flatMap(\.items).map(\.id),
                       ["schedule-" + attendance.id, "schedule-" + rest.id, "meetup-" + meetup.id])
        let cached = try await reopened.festivalMap(festivalID: DemoFixture.festivalID, revision: oldMarker.mapId)
        XCTAssertEqual(cached?.data, oldRevision.data)
        XCTAssertNotNil(cached?.decodedImage())
        let requests = await unreachable.requestCount()
        XCTAssertEqual(requests, 0)
    }

    private func temporarySnapshot() -> URL {
        URL.temporaryDirectory.appendingPathComponent(UUID().uuidString).appendingPathComponent("snapshot.json")
    }
}
