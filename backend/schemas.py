from .models import *
from pydantic import Field, field_validator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

class RegistrationRequest(Model):
    name: str = Field(min_length=1)
    email: str = Field(min_length=3)
    password: str = Field(min_length=8)
class LoginRequest(Model):
    email: str
    password: str
class AuthResponse(Model):
    access_token: str
    token_type: str = "bearer"
    user: User
class GroupCreateRequest(Model):
    name: str
    festival_id: UUID
class InvitationCreateRequest(Model):
    # Organizers invite friends by the email they registered with, not by an
    # internal user ID nobody knows. Matched case-insensitively.
    email: str
class FestivalCreateRequest(Model):
    name: str
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    # IANA zone where the festival takes place, e.g. "America/Detroit". Clock
    # times people type ("6 pm") are read in this zone.
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown timezone '{value}'; use an IANA name like 'America/Detroit'")
        return value
class FestivalUpdateRequest(Model):
    location: str | None = None


class PerformanceCreateRequest(Model):
    artist_id: UUID
    stage_id: UUID
    start_time: AwareDatetime
    end_time: AwareDatetime
class PerformanceUpdateRequest(Model):
    artist_id: UUID | None = None
    stage_id: UUID | None = None
    start_time: AwareDatetime | None = None
    end_time: AwareDatetime | None = None
class StageCreateRequest(Model):
    name: str = Field(min_length=1, max_length=100)
    location: str | None = Field(default=None, max_length=200)
class StageUpdateRequest(Model):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    location: str | None = Field(default=None, max_length=200)
class ArtistCreateRequest(Model):
    name: str = Field(min_length=1, max_length=200)
class ArtistPreferenceRequest(Model):
    priority: Literal["must_see", "interested", "skip"]
class ScheduleCreateRequest(Model):
    name: str
class ScheduleUpdateRequest(Model):
    name: str | None = None
    is_active: bool | None = None
class PersonalScheduleRequest(Model):
    items: list[ScheduleItem]
    schedule_id: UUID | None = None
    copied_item_ids: dict[UUID, UUID] = Field(default_factory=dict)

class GroupAgendaItem(Model):
    id: UUID
    performance_id: UUID | None = None
    item_type: Literal["performance", "break"]
    start_time: AwareDatetime
    end_time: AwareDatetime
    break_name: str | None = None
    break_location: str | None = None
    marker: MapMarker | None = None

class GroupAgendaRequest(Model):
    expected_revision: int = Field(ge=0)
    items: list[GroupAgendaItem]
    allow_walking_conflicts: bool = False
    walking_minutes: int | None = Field(default=None, ge=0, le=120)

class RevisionItem(Model):
    item_type: str
    performance_id: UUID | None
    label: str
    stage: str | None
    location: str | None = None
    marker: MapMarker | None = None
    start_time: AwareDatetime
    end_time: AwareDatetime

class RevisionChange(Model):
    before: RevisionItem | None = None
    after: RevisionItem | None = None

class PersonalScheduleRevision(Model):
    id: UUID
    schedule_id: UUID
    user_id: UUID
    saved_at: AwareDatetime
    changes: list[RevisionChange]

class GroupScheduleRevision(PersonalScheduleRevision):
    group_id: UUID

class NaturalLanguageRequest(Model):
    text: str = Field(min_length=1, max_length=10000)
class ConstraintCreateRequest(Model):
    user_id: UUID | None = None
    type: str
    parameters_json: str
    # A confirmed revision of an earlier input (same member scope) replaces it in one step.
    replaces_id: UUID | None = None
class ParsedConstraintResponse(Model):
    constraints: list[ConstraintCreateRequest]
    explanation: str
class ScheduleGenerationRequest(Model):
    objective: Literal["balanced", "max_must_sees", "max_together"] | None = None
    walking_minutes: int | None = Field(default=None, ge=0, le=120)
    # Compare the new options with this unapplied option instead of the applied group plan.
    baseline_option_id: UUID | None = None
class ScheduleSuggestionRequest(NaturalLanguageRequest):
    walking_minutes: int | None = Field(default=None, ge=0, le=120)
class ScheduleGenerationResponse(Model):
    options: list[ScheduleOption]
    diagnostics: list[ScheduleDiagnostic] = Field(default_factory=list)
class MeetupCreateRequest(Model):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    marker: MapMarker | None = None
    location: str
    meetup_time: AwareDatetime
class MeetupUpdateRequest(Model):
    location: str | None = None
    meetup_time: AwareDatetime | None = None
    status: Literal["planned", "cancelled", "completed"] | None = None
class MeetupResponseRequest(Model):
    response: Literal["yes", "no", "maybe"]
class SpotifyImportRequest(Model):
    artist_ids: list[str]
class SpotifyConnectResponse(Model):
    authorization_url: str
class ConflictItemDraft(Model):
    """One row of an unsaved personal plan. The server checks it against the lineup before use."""
    id: str | None = Field(default=None, max_length=64)
    item_type: Literal["performance", "break", "meetup"] = "performance"
    performance_id: UUID | None = None
    user_id: UUID | None = None
    start_time: AwareDatetime
    end_time: AwareDatetime
    break_name: str | None = Field(default=None, max_length=120)
    break_location: str | None = Field(default=None, max_length=240)
class ConflictRequest(Model):
    # Performances to explain. Without `items` the caller's saved personal plan is the context.
    performance_ids: list[UUID] = Field(default_factory=list, max_length=200)
    items: list[ConflictItemDraft] | None = Field(default=None, max_length=300)
    walking_minutes: int | None = Field(default=None, ge=0, le=120)
class ExplanationResponse(Model):
    explanation: str
class ConflictPerformance(Model):
    performance_id: str
    artist_name: str
    stage_name: str
    start_time: AwareDatetime  # attendance window
    end_time: AwareDatetime
    set_start_time: AwareDatetime  # official set
    set_end_time: AwareDatetime
class ProposedItem(Model):
    id: str | None = None  # the existing item's id; None for a newly added set
    item_type: str
    performance_id: str | None = None
    start_time: AwareDatetime
    end_time: AwareDatetime
    break_name: str | None = None
    break_location: str | None = None
class ConflictChange(Model):
    action: Literal["adjust", "replace"]
    performance_id: str
    replaced_performance_id: str | None = None
    artist_name: str
    stage_name: str
    start_time: AwareDatetime
    end_time: AwareDatetime
    previous_start_time: AwareDatetime | None = None
    previous_end_time: AwareDatetime | None = None
class ConflictRecommendation(Model):
    kind: Literal["leave_earlier", "arrive_later", "shorten_both", "other_set_same_artist", "replacement"]
    message: str
    changes: list[ConflictChange]
    proposed_items: list[ProposedItem]
    preference_change: float
    resolves_all_conflicts: bool
class ConflictDetail(Model):
    type: Literal["overlap", "walking"]
    performance_ids: list[str]
    performances: list[ConflictPerformance]
    other_label: str | None = None  # a break or meetup involved in the conflict
    overlap_minutes: float | None = None
    available_minutes: float | None = None
    required_walk_minutes: float | None = None
    shortfall_minutes: float | None = None
    message: str
    recommendations: list[ConflictRecommendation] = Field(default_factory=list)
    no_alternative_reason: str | None = None
class ConflictExplanationResponse(ExplanationResponse):
    conflicts: list[ConflictDetail] = Field(default_factory=list)
    schedule_source: Literal["saved_plan", "unsaved_edits", "selected_performances"]
    walking_minutes: float
class APIError(Model):
    code: str
    message: str

class MeetupProposalCreateRequest(Model):
    marker: MapMarker | None = None
    location: str | None = Field(default=None, min_length=1, max_length=500)
    meetup_time: AwareDatetime | None = None

class MeetupProposalResponseRequest(Model):
    response: Literal['accepted', 'rejected']
    note: str | None = Field(default=None, max_length=1000)

class SpotifyConnectionStatus(Model):
    connected: bool
