import XCTest
@testable import SetSync

/// API models and presentation logic for conflict recommendations (#27) and option change explanations (#28).
final class ConflictAndChangeTests: XCTestCase {
    private let conflictJSON = #"""
    {"explanation":"You leave Nova at Grove at 15:00, and Kite at Canopy starts at 15:05.","schedule_source":"unsaved_edits","walking_minutes":10,
     "conflicts":[{"type":"walking","performance_ids":["p1","p2"],"message":"You leave Nova at Grove at 15:00, and Kite at Canopy starts at 15:05.",
       "available_minutes":5,"required_walk_minutes":10,"shortfall_minutes":5,"no_alternative_reason":null,
       "recommendations":[{"kind":"leave_earlier","message":"Leave Nova at 14:55 instead of 15:00.","preference_change":0,"resolves_all_conflicts":true,
         "changes":[{"action":"adjust","performance_id":"p1","artist_name":"Nova","stage_name":"Grove","start_time":"2026-11-12T14:00:00Z","end_time":"2026-11-12T14:55:00Z"}],
         "proposed_items":[{"id":"a","item_type":"performance","performance_id":"p1","start_time":"2026-11-12T14:00:00Z","end_time":"2026-11-12T14:55:00Z"},
                           {"id":null,"item_type":"performance","performance_id":"p3","start_time":"2026-11-12T15:05:00Z","end_time":"2026-11-12T16:05:00Z"}]},
        {"kind":"replacement","message":"Keep Nova and swap Kite for Lumen.","preference_change":-1,"resolves_all_conflicts":false,
         "changes":[],"proposed_items":[]}]}]}
    """#

    func testConflictResponseDecodesWalkingFactsAndRecommendationKinds() throws {
        let response = try APIClient.decoder().decode(ConflictExplanationResponse.self, from: Data(conflictJSON.utf8))
        let conflict = try XCTUnwrap(response.conflicts?.first)
        XCTAssertEqual(response.scheduleSource, "unsaved_edits")
        XCTAssertEqual(conflict.availableMinutes, 5)
        XCTAssertEqual(conflict.shortfallMinutes, 5)
        XCTAssertEqual(conflict.recommendations.map(\.isAttendanceAdjustment), [true, false])
        XCTAssertFalse(conflict.recommendations[1].resolvesAllConflicts)
    }

    func testOlderExplanationResponsesStillDecode() throws {
        let response = try APIClient.decoder().decode(ConflictExplanationResponse.self, from: Data(#"{"explanation":"No conflicts found."}"#.utf8))
        XCTAssertNil(response.conflicts)
    }

    func testRecommendationKeepsExistingItemsAndAddsNewOnes() throws {
        let response = try APIClient.decoder().decode(ConflictExplanationResponse.self, from: Data(conflictJSON.utf8))
        let recommendation = try XCTUnwrap(response.conflicts?.first?.recommendations.first)
        let inherited = ScheduleItem(id: "a", scheduleId: "s", performanceId: "p1", userId: nil, itemType: "performance",
                                     startTime: "2026-11-12T14:00:00Z", endTime: "2026-11-12T15:00:00Z", isInherited: true)
        let items = ConflictAnalysis.items(recommendation, original: [inherited], user: "me", scheduleID: "s")
        XCTAssertEqual(items.count, 2)
        XCTAssertEqual(items[0].id, "a")
        XCTAssertEqual(items[0].isInherited, true, "savePersonal turns inherited rows into personal copies")
        XCTAssertEqual(items[0].endTime, "2026-11-12T14:55:00Z")
        XCTAssertNotEqual(items[1].id, "a")
        XCTAssertEqual(items[1].userId, "me")
        XCTAssertEqual(items[1].scheduleId, "s")
    }

    func testIssueMatchesServerConflictByPerformances() throws {
        let response = try APIClient.decoder().decode(ConflictExplanationResponse.self, from: Data(conflictJSON.utf8))
        func item(_ id: String, _ performance: String) -> ScheduleItem {
            ScheduleItem(id: id, scheduleId: "s", performanceId: performance, userId: "me", itemType: "performance", startTime: "", endTime: "")
        }
        let issue = TimingIssue(first: item("a", "p1"), second: item("b", "p2"), overlap: false, availableMinutes: 5, walkMinutes: 10)
        XCTAssertEqual(ConflictAnalysis.match(issue, in: response.conflicts ?? [])?.type, "walking")
        let unrelated = TimingIssue(first: item("c", "x"), second: item("d", "y"), overlap: true, availableMinutes: 0, walkMinutes: 0)
        XCTAssertNil(ConflictAnalysis.match(unrelated, in: response.conflicts ?? []))
    }

    func testOptionChangesDecodePerMemberAndListEachChange() throws {
        let details = #"""
        {"items":[],"summary":"Balanced","changes":{"me":{"baseline":"applied_plan","summary":"Compared with the applied group plan, this plan adds the dinner.",
          "added":[{"performance_id":"p5","artist_name":"Vale","stage_name":"Canopy","text":"19:00-20:00","reason":"required"}],
          "removed":[{"performance_id":"p2","artist_name":"Echo","stage_name":"Canopy","text":"18:00-19:00","reason":"to make room for the dinner 18:00-18:45"}],
          "replaced":[],"adjusted":[{"performance_id":"p1","artist_name":"Nova","before":{"text":"17:00-18:00"},"after":{"text":"17:00-17:50"}}],
          "breaks_added":[{"kind":"break","label":"dinner","text":"18:00-18:45"}],"breaks_moved":[],"breaks_removed":[],
          "requirements":[{"type":"break","text":"Takes the 45-minute dinner break.","hard":true,"preview_only":false},
                          {"type":"preferred_stage","text":"2 of 3 sets are at Grove.","hard":false,"preview_only":false}],
          "score_before":6,"score_after":5}}}
        """#
        let decoded = try APIClient.decoder().decode(OptionDetails.self, from: Data(details.utf8))
        let change = try XCTUnwrap(decoded.changes["me"])
        XCTAssertEqual(change.baselineTitle, "Compared with the applied group plan")
        XCTAssertEqual(change.lines.map(\.text), [
            "Adds Vale · Canopy 19:00-20:00",
            "Removes Echo · Canopy 18:00-19:00 — to make room for the dinner 18:00-18:45",
            "Nova: 17:00-18:00 → 17:00-17:50",
            "Adds dinner 18:00-18:45",
        ])
        XCTAssertEqual(change.requirements?.filter(\.hard).count, 1)
        XCTAssertEqual(decoded.explanation, "Balanced")
    }

    func testOptionsWithoutChangesStillDecode() throws {
        let decoded = try APIClient.decoder().decode(OptionDetails.self, from: Data(#"{"items":[],"explanation":"Plain"}"#.utf8))
        XCTAssertTrue(decoded.changes.isEmpty)
        XCTAssertEqual(decoded.explanation, "Plain")
    }

    func testRevisionAndSuggestionFieldsRoundTrip() throws {
        let body = ConstraintCreateRequest(userId: "me", type: "break", parametersJson: "{}", replacesId: "old")
        let dict = try XCTUnwrap(JSONSerialization.jsonObject(with: APIClient.encode(body)) as? [String: Any])
        XCTAssertEqual(dict["replaces_id"] as? String, "old")
        let plain = try XCTUnwrap(JSONSerialization.jsonObject(with: APIClient.encode(ConstraintCreateRequest(userId: nil, type: "break", parametersJson: "{}"))) as? [String: Any])
        XCTAssertNil(plain["replaces_id"])
        let diagnostic = try APIClient.decoder().decode(ScheduleDiagnostic.self, from: Data(#"{"code":"requirement_conflict","message":"m","suggestion":"Make one a Must See."}"#.utf8))
        XCTAssertEqual(diagnostic.suggestion, "Make one a Must See.")
    }
}
