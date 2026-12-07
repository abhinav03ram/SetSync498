import XCTest
@testable import SetSync

/// Group-added stages and performances, against the demo repository that mirrors the server rules.
@MainActor final class GroupLineupTests: XCTestCase {
    private func demoStore() async -> AppStore {
        let store = AppStore(repository: MockRepository())
        await store.start()
        return store
    }
    private func at(_ time: String) -> Date { FestivalClock.date(DemoFixture.timestamp(time))! }

    func testMemberAddsStageArtistAndPerformanceByName() async throws {
        let store = await demoStore()
        XCTAssertTrue(store.canAddPerformances)
        XCTAssertEqual(store.stages.count, 3)
        let published = try XCTUnwrap(store.performances.first)
        XCTAssertFalse(store.canEdit(published))

        let stage = try await store.createStage(name: "  Side Tent ")
        XCTAssertEqual(stage.name, "Side Tent")
        XCTAssertEqual(stage.groupId, DemoFixture.groupID)
        XCTAssertTrue(store.stages.contains { $0.id == stage.id })
        let artist = try await store.findOrCreateArtist(name: "Local DJ")
        let again = try await store.findOrCreateArtist(name: "local dj")
        XCTAssertEqual(artist.id, again.id)
        let found = try await store.searchArtists("loc")
        XCTAssertEqual(found.map(\.name), ["Local DJ"])

        try await store.savePerformance(existing: nil, artistID: artist.id, stageID: stage.id, start: at("17:00"), end: at("17:45"))
        let added = try XCTUnwrap(store.performances.first { $0.artistId == artist.id })
        XCTAssertTrue(added.isGroupAdded)
        XCTAssertTrue(store.canEdit(added))
        XCTAssertEqual(store.artist(added.artistId), "Local DJ")
        XCTAssertEqual(store.stage(added.stageId), "Side Tent")

        // The published festival lineup, which other groups see, is unchanged.
        let festivalLineup = try await store.repository.performances(festivalID: DemoFixture.festivalID)
        XCTAssertFalse(festivalLineup.contains { $0.id == added.id })

        try await store.savePerformance(existing: added, artistID: artist.id, stageID: stage.id, start: at("18:00"), end: at("18:30"))
        XCTAssertEqual(store.performances.first { $0.id == added.id }?.startTime, FestivalClock.iso(at("18:00")))
        try await store.deletePerformance(added)
        XCTAssertFalse(store.performances.contains { $0.id == added.id })
    }

    func testGroupSetCannotClashWithPublishedSets() async throws {
        let store = await demoStore()
        let artist = try await store.findOrCreateArtist(name: "Local DJ")
        // Demo: Nova plays Main Stage 17:00–17:45.
        do {
            try await store.savePerformance(existing: nil, artistID: artist.id, stageID: DemoFixture.id(20), start: at("17:30"), end: at("18:00"))
            XCTFail("Expected a stage clash")
        } catch { XCTAssertTrue(error.localizedDescription.contains("Main Stage already has Nova"), error.localizedDescription) }
        let tent = try await store.createStage(name: "Tent")
        do {
            try await store.savePerformance(existing: nil, artistID: DemoFixture.id(30), stageID: tent.id, start: at("17:30"), end: at("18:00"))
            XCTFail("Expected an artist clash")
        } catch { XCTAssertTrue(error.localizedDescription.contains("Nova is already playing"), error.localizedDescription) }
        try await store.savePerformance(existing: nil, artistID: artist.id, stageID: DemoFixture.id(20), start: at("17:45"), end: at("18:15"))
    }

    func testPublishedSetsAndStagesAreReadOnly() async throws {
        let store = await demoStore()
        let published = try XCTUnwrap(store.performances.first)
        do { try await store.deletePerformance(published); XCTFail("Expected published set to be read-only") } catch {}
        do {
            let _: Stage = try await store.repository.execute(try .write("groups/\(DemoFixture.groupID)/stages/\(DemoFixture.id(20))", method: "PATCH", StageCreateRequest(name: "Renamed")))
            XCTFail("Expected published stage to be read-only")
        } catch {}
        do { _ = try await store.createStage(name: "main stage"); XCTFail("Expected duplicate stage name to fail") } catch {}
    }

    func testOlderSavedPerformancesStillDecode() throws {
        let json = #"{"id":"1","festival_id":"2","artist_id":"3","stage_id":"4","start_time":"2026-11-14T17:00:00-05:00","end_time":"2026-11-14T17:45:00-05:00"}"#
        let performance = try APIClient.decoder().decode(Performance.self, from: Data(json.utf8))
        XCTAssertNil(performance.groupId)
        XCTAssertFalse(performance.isGroupAdded)
    }
}
