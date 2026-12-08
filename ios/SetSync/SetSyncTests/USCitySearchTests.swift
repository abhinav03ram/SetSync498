import XCTest
@testable import SetSync

final class USCitySearchTests: XCTestCase {
    func testAppBundleContainsOfficialPlaces() throws {
        XCTAssertEqual(Bundle.main.bundleURL.pathExtension, "app")
        XCTAssertNotNil(Bundle.main.url(forResource: "us_cities", withExtension: "json"))
        let places = try USCitySearch.loadPlaces()
        XCTAssertEqual(places.count, 32_071)
        XCTAssertEqual(Set(places.map(\.state)), Set(USCity.states.keys))
        XCTAssertEqual(USCity.states.count, 51)
        XCTAssertEqual(Set(places.map(\.id)).count, places.count)
        XCTAssertTrue(places.allSatisfy { place in
            place.city.nonempty != nil && place.id.count == 7 && place.id.allSatisfy(\.isNumber)
        })
        XCTAssertTrue(places.contains(USCity(id: "2622000", city: "Detroit", state: "MI")))
        XCTAssertTrue(places.contains { $0.city == "Abanda" && $0.state == "AL" })
        XCTAssertGreaterThan(Set(places.filter { $0.city == "Portland" }.map(\.state)).count, 1)
    }

    func testSearchByCityAndState() async throws {
        let search = try await USCitySearch.bundled.value
        XCTAssertTrue(search.suggestions(for: "Det").contains { $0.location == "Detroit, MI" })
        XCTAssertEqual(search.suggestions(for: "Ann Arb").first?.location, "Ann Arbor, MI")
        XCTAssertEqual(search.suggestions(for: "CHICAGO").first?.location, "Chicago, IL")
        XCTAssertEqual(search.suggestions(for: "Miami FL").first?.location, "Miami, FL")
        XCTAssertEqual(search.suggestions(for: "  detroit,   Michigan ").first?.location, "Detroit, MI")
        XCTAssertEqual(search.suggestions(for: "Portland OR").first?.location, "Portland, OR")
        XCTAssertEqual(search.suggestions(for: "Portland Maine").first?.location, "Portland, ME")
        XCTAssertEqual(search.suggestions(for: "Charleston West Virginia").first?.location, "Charleston, WV")
        for state in ["Michigan", "mi"] {
            let suggestions = search.suggestions(for: state)
            XCTAssertFalse(suggestions.isEmpty)
            XCTAssertTrue(suggestions.allSatisfy { $0.state == "MI" })
            XCTAssertEqual(suggestions.count, 7)
        }
        XCTAssertTrue(search.suggestions(for: " , ").isEmpty)
        XCTAssertTrue(search.suggestions(for: "zzzzqqqq").isEmpty)
    }

    func testRankingIsDeterministicForDuplicateNames() {
        let places = [
            USCity(id: "4", city: "Lakeside York", state: "MI"),
            USCity(id: "1", city: "York", state: "PA"),
            USCity(id: "3", city: "Yorkville", state: "MI"),
            USCity(id: "2", city: "York", state: "ME")
        ]
        let search = USCitySearch(places: places)
        XCTAssertEqual(search.suggestions(for: "York").map(\.id), ["2", "1", "3", "4"])
        XCTAssertEqual(search.suggestions(for: "York, PA").map(\.id), ["1"])
        XCTAssertEqual(USCitySearch(places: Array(places.reversed())).suggestions(for: "York"),
                       search.suggestions(for: "York"))
    }

    @MainActor func testSelectionRequiredForCreateAndChangedLegacyLocation() async throws {
        let store = AppStore(repository: MockRepository())
        await store.start()
        let legacy = try XCTUnwrap(store.festivals.first)
        var draft = FestivalLocationDraft(original: legacy.location)
        XCTAssertEqual(try draft.locationForEdit(), legacy.location)
        try await store.updateFestivalLocation(draft, for: legacy)
        XCTAssertEqual(store.festivals.first?.location, legacy.location)
        draft.type("Ann Arbor")
        XCTAssertThrowsError(try draft.locationForEdit())
        let annArbor = USCity(id: "2603000", city: "Ann Arbor", state: "MI")
        draft.select(annArbor)
        XCTAssertEqual(draft.text, "Ann Arbor, MI")
        try await store.updateFestivalLocation(draft, for: legacy)
        let fetched: Festival = try await store.repository.execute(APIRequest("festivals/" + legacy.id))
        XCTAssertEqual(fetched.location, "Ann Arbor, MI")
        XCTAssertEqual(fetched.name, legacy.name)
        let map = try await store.festivalMap(festivalID: legacy.id)
        XCTAssertNotNil(map)

        var create = FestivalLocationDraft()
        create.type("Ann Arbor, MI")
        XCTAssertThrowsError(try create.selectedLocation())
        create.select(annArbor)
        let request = FestivalCreateRequest(name: "Test Fest", location: try create.selectedLocation(),
                                            startDate: nil, endDate: nil, timezone: "America/Detroit")
        let created: Festival = try await store.repository.execute(try .write("festivals", request))
        XCTAssertEqual(created.location, "Ann Arbor, MI")
        let upload = try MapImageUpload(XCTUnwrap(DemoFixture.sampleMap.data))
        try await store.uploadFestivalMap(festivalID: created.id, upload: upload)
        let newMap = try await store.festivalMap(festivalID: created.id)
        XCTAssertEqual(newMap?.data, upload.data)
        create.type("Ann Arbor, M")
        XCTAssertThrowsError(try create.selectedLocation())
        create.type("")
        XCTAssertThrowsError(try create.selectedLocation())
    }
}
