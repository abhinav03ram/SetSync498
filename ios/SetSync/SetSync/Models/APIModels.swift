import Foundation

struct User: Codable, Identifiable, Sendable {
    let id: String
    let name: String
    let email: String
    let createdAt: String
}

struct Festival: Codable, Identifiable, Sendable {
    let id: String
    let name: String
    let location: String?
    let startDate: String?
    let endDate: String?
    /// IANA zone where the festival takes place, e.g. "America/Detroit". Optional so older saved copies still decode.
    let timezone: String?
    var createdBy: String? = nil
}

struct Stage: Codable, Identifiable, Sendable {
    let id: String
    let festivalId: String
    let name: String
    let location: String?
    /// Set when a group added this stage; nil for the festival's published stages.
    var groupId: String? = nil
    var createdBy: String? = nil
}

struct Artist: Codable, Identifiable, Sendable {
    let id: String
    let name: String
    let spotifyId: String?
}

struct Performance: Codable, Identifiable, Sendable {
    var artistName: String? = nil
    var stageName: String? = nil
    let id: String
    let festivalId: String
    let artistId: String
    let stageId: String
    let startTime: String
    let endTime: String
    /// Set when a group added this set; nil for the published festival lineup.
    /// Optional so older saved offline copies still decode.
    var groupId: String? = nil
    var createdBy: String? = nil
    /// Only sets a group added can be edited or deleted, and only by that group.
    var isGroupAdded: Bool { groupId != nil }
}

struct Group: Codable, Identifiable, Sendable {
    let id: String
    let name: String
    let festivalId: String
    let creatorId: String
    let createdAt: String
}

struct Invitation: Codable, Identifiable, Sendable {
    let id: String
    let groupId: String
    let invitedUserId: String
    let invitedBy: String
    let status: String
    let createdAt: String
    // Display names joined by the server. An invitee is not a group member yet,
    // so these are the only way to show who invited them and to which group.
    // Optional so older saved offline copies and demo rows still decode.
    var groupName: String? = nil
    var invitedByName: String? = nil
    var invitedUserName: String? = nil
}

struct ArtistPreference: Codable, Identifiable, Sendable {
    let id: String
    let groupId: String
    let userId: String
    let artistId: String
    let priority: String
}

struct Schedule: Codable, Identifiable, Sendable {
    let id: String
    let groupId: String
    let name: String
    let createdBy: String
    let createdAt: String
    let isActive: Bool
    var items: [ScheduleItem]? = nil
    var revision: Int? = nil
}

struct ScheduleOption: Codable, Identifiable, Sendable {
    let id: String
    let groupId: String
    let scheduleId: String?
    let optionType: String
    let score: Double
    let detailsJson: String
}

struct ScheduleItem: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let scheduleId: String
    let performanceId: String?
    let userId: String?
    let itemType: String
    let startTime: String
    let endTime: String
    var breakName: String? = nil
    var breakLocation: String? = nil
    var marker: MapMarker? = nil
    var isInherited: Bool? = nil
}

struct SchedulingConstraint: Codable, Identifiable, Sendable {
    let id: String
    let groupId: String
    let userId: String?
    let type: String
    let parametersJson: String
}

struct Meetup: Codable, Identifiable, Sendable {
    var marker: MapMarker? = nil
    var title: String? = nil
    var myResponse: String? = nil
    var acceptedCount: Int? = nil
    var memberResponses: [String: String]? = nil
    let id: String
    let groupId: String
    let location: String
    let meetupTime: String
    let createdBy: String
    let status: String
}

struct GroupMember: Codable, Sendable {
    var name: String? = nil
    var email: String? = nil
    let groupId: String
    let userId: String
    let joinedAt: String
}
struct MeetupResponse: Codable, Sendable {
    let meetupId: String
    let userId: String
    let response: String
}
struct APIError: Codable, Error, Sendable {
    let code: String
    let message: String
}

struct ArtistPreferenceRequest: Codable, Sendable {
    let priority: String
}

struct AuthResponse: Codable, Sendable {
    let accessToken: String
    let tokenType: String
    let user: User
}

struct ConflictRequest: Codable, Sendable {
    let performanceIds: [String]
    /// The member's complete plan, including unsaved edits. The server checks it against the lineup.
    var items: [ConflictItemDraft]? = nil
    var walkingMinutes: Int? = nil
}

struct ConflictItemDraft: Codable, Equatable, Sendable {
    let id: String
    let itemType: String
    let performanceId: String?
    let startTime: String
    let endTime: String
    var breakName: String? = nil
    var breakLocation: String? = nil

    init(_ item: ScheduleItem) {
        id = item.id; itemType = item.itemType; performanceId = item.performanceId
        startTime = item.startTime; endTime = item.endTime
        breakName = item.breakName; breakLocation = item.breakLocation
    }
}

struct ConstraintCreateRequest: Codable, Sendable {
    let userId: String?
    let type: String
    let parametersJson: String
    /// A confirmed revision of this saved input, which the server replaces in one step.
    var replacesId: String? = nil
}

struct ExplanationResponse: Codable, Sendable {
    let explanation: String
}

/// Deterministic conflict analysis from POST /ai/explain-conflict.
struct ConflictExplanationResponse: Codable, Sendable {
    let explanation: String
    var conflicts: [ConflictDetail]? = nil
    var scheduleSource: String? = nil
    var walkingMinutes: Double? = nil
}

struct ConflictDetail: Codable, Equatable, Sendable {
    let type: String
    let performanceIds: [String]
    let message: String
    var otherLabel: String? = nil
    var overlapMinutes: Double? = nil
    var availableMinutes: Double? = nil
    var requiredWalkMinutes: Double? = nil
    var shortfallMinutes: Double? = nil
    var recommendations: [ConflictRecommendation] = []
    var noAlternativeReason: String? = nil
}

struct ConflictRecommendation: Codable, Equatable, Sendable, Identifiable {
    let kind: String
    let message: String
    let changes: [ConflictChange]
    let proposedItems: [ProposedItem]
    let preferenceChange: Double
    let resolvesAllConflicts: Bool
    var id: String { kind + message }
    /// Attendance adjustments keep every set; the other kinds swap in a different performance.
    var isAttendanceAdjustment: Bool { ["leave_earlier", "arrive_later", "shorten_both"].contains(kind) }
}

struct ConflictChange: Codable, Equatable, Sendable {
    let action: String
    let performanceId: String
    var replacedPerformanceId: String? = nil
    let artistName: String
    let stageName: String
    let startTime: String
    let endTime: String
    var previousStartTime: String? = nil
    var previousEndTime: String? = nil
}

struct ProposedItem: Codable, Equatable, Sendable {
    let id: String?
    let itemType: String
    let performanceId: String?
    let startTime: String
    let endTime: String
    var breakName: String? = nil
    var breakLocation: String? = nil
}

struct FestivalUpdateRequest: Codable, Sendable {
    let location: String
}

struct FestivalCreateRequest: Codable, Sendable {
    let name: String
    let location: String?
    let startDate: String?
    let endDate: String?
    let timezone: String
}

struct GroupCreateRequest: Codable, Sendable {
    let name: String
    let festivalId: String
}

/// Invites a friend by the email they signed up with; the server finds the account.
struct InvitationCreateRequest: Codable, Sendable {
    let email: String
}

struct LoginRequest: Codable, Sendable {
    let email: String
    let password: String
}

struct MeetupCreateRequest: Codable, Sendable {
    var marker: MapMarker? = nil
    var title: String? = nil
    let location: String
    let meetupTime: String
}

struct MeetupResponseRequest: Codable, Sendable {
    let response: String
}

struct MeetupUpdateRequest: Codable, Sendable {
    let location: String?
    let meetupTime: String?
    let status: String?
}

struct NaturalLanguageRequest: Codable, Sendable {
    let text: String
    var walkingMinutes: Int? = nil
}

struct ParsedConstraintResponse: Codable, Sendable {
    let constraints: [ConstraintCreateRequest]
    let explanation: String
}

struct PerformanceCreateRequest: Codable, Sendable {
    let artistId: String
    let stageId: String
    let startTime: String
    let endTime: String
}

struct PerformanceUpdateRequest: Codable, Sendable {
    let artistId: String?
    let stageId: String?
    let startTime: String?
    let endTime: String?
}

struct StageCreateRequest: Codable, Sendable {
    let name: String
    var location: String? = nil
}

struct ArtistCreateRequest: Codable, Sendable {
    let name: String
}

struct PersonalScheduleRequest: Codable, Sendable {
    let items: [ScheduleItem]
    var scheduleId: String? = nil
    var copiedItemIds: [String: String]? = nil
}

struct GroupAgendaRequest: Encodable, Sendable {
    struct Item: Encodable, Sendable {
        let id: String
        let performanceId: String?
        let itemType: String
        let startTime: String
        let endTime: String
        let breakName: String?
        let breakLocation: String?
        let marker: MapMarker?

        init(_ item: ScheduleItem) {
            id = item.id
            performanceId = item.performanceId
            itemType = item.itemType
            startTime = item.startTime
            endTime = item.endTime
            breakName = item.breakName
            breakLocation = item.breakLocation
            marker = item.marker
        }
    }

    let expectedRevision: Int
    let items: [Item]
    let allowWalkingConflicts: Bool
    let walkingMinutes: Int
}

struct PersonalScheduleRevision: Decodable, Identifiable, Sendable {
    let id: String
    let scheduleId: String
    let userId: String
    let savedAt: String
    let changes: [ScheduleRevisionChange]
}

struct ScheduleRevisionChange: Decodable, Sendable {
    let before: ScheduleRevisionItem?
    let after: ScheduleRevisionItem?
}

struct ScheduleRevisionItem: Decodable, Sendable {
    let label: String
    let stage: String?
    let location: String?
    let startTime: String
    let endTime: String
    var marker: MapMarker? = nil
}

struct RegistrationRequest: Codable, Sendable {
    let name: String
    let email: String
    let password: String
}

struct ScheduleCreateRequest: Codable, Sendable {
    let name: String
}

struct ScheduleGenerationResponse: Codable, Sendable {
    let options: [ScheduleOption]
    var diagnostics: [ScheduleDiagnostic]? = nil
}

struct ScheduleDiagnostic: Codable, Equatable, Sendable {
    let code: String
    let message: String
    var userId: String? = nil
    var performanceId: String? = nil
    /// An input change the member could make. Never applied automatically.
    var suggestion: String? = nil
}

enum ScheduleObjective: String, Codable, CaseIterable, Sendable {
    case balanced
    case maxMustSees = "max_must_sees"
    case maxTogether = "max_together"

    var title: String {
        switch self {
        case .balanced: "Balanced"
        case .maxMustSees: "Maximize Must Sees"
        case .maxTogether: "Maximize Togetherness"
        }
    }
}

struct ScheduleGenerationRequest: Encodable, Sendable {
    let objective: ScheduleObjective?
    let walkingMinutes: Int
}

struct ScheduleUpdateRequest: Codable, Sendable {
    let name: String?
    let isActive: Bool?
}

struct SpotifyConnectResponse: Codable, Sendable {
    let authorizationUrl: String
}

struct SpotifyImportRequest: Codable, Sendable {
    let artistIds: [String]
}

struct MeetupProposalVote: Codable, Sendable {
    let userId: String
    let userName: String
    let response: String
    let note: String?
    let respondedAt: String?
}
struct MeetupChangeProposal: Codable, Identifiable, Sendable {
    var originalMarker: MapMarker? = nil
    var proposedMarker: MapMarker? = nil
    let id: String
    let groupId: String
    let meetupId: String
    let proposedBy: String
    let proposedByName: String
    let originalLocation: String
    let originalMeetupTime: String
    let proposedLocation: String
    let proposedMeetupTime: String
    let status: String
    let createdAt: String
    let resolvedAt: String?
    let votes: [MeetupProposalVote]
    let isCurrent: Bool
}
struct MeetupProposalCreateRequest: Encodable, Sendable {
    let location: String?
    let meetupTime: String?
    var marker: MapMarker? = nil
    var changesMarker = false

    private enum CodingKeys: String, CodingKey { case location, meetupTime, marker }

    func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(location, forKey: .location)
        try values.encodeIfPresent(meetupTime, forKey: .meetupTime)
        if changesMarker { try values.encode(marker, forKey: .marker) }
    }
}
struct MeetupProposalResponseRequest: Codable, Sendable {
    let response: String
    let note: String?
}

struct SpotifyConnectionStatus: Codable, Sendable {
    let connected: Bool
}
