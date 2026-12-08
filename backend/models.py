from pydantic import BaseModel, ConfigDict, AwareDatetime, Field, field_validator
from uuid import UUID
from datetime import date
from typing import Literal

class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

class User(Model):
    id: UUID
    name: str
    email: str
    created_at: AwareDatetime

class Festival(Model):
    id: UUID
    name: str
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    timezone: str = "UTC"
    created_by: UUID | None = None

class FestivalMapMetadata(Model):
    id: UUID
    festival_id: UUID
    content_type: Literal["image/jpeg", "image/png"]
    created_at: AwareDatetime


class Stage(Model):
    id: UUID
    festival_id: UUID
    name: str
    location: str | None = None
    # None for the festival's published stages; set when a group added it.
    group_id: UUID | None = None
    created_by: UUID | None = None

class Artist(Model):
    id: UUID
    name: str
    spotify_id: str | None = None

class Performance(Model):
    id: UUID
    festival_id: UUID
    artist_id: UUID
    stage_id: UUID
    start_time: AwareDatetime
    end_time: AwareDatetime
    # Display names joined from artists/stages so clients can show
    # "Nova · Grove" instead of raw IDs. Optional so the response stays
    # backward compatible with clients that only read the IDs.
    artist_name: str | None = None
    stage_name: str | None = None
    # None for the published lineup; set when a group added the set. Only
    # that group sees it, and only its members may edit or delete it.
    group_id: UUID | None = None
    created_by: UUID | None = None

class Group(Model):
    id: UUID
    name: str
    festival_id: UUID
    creator_id: UUID
    created_at: AwareDatetime

class GroupMember(Model):
    group_id: UUID
    user_id: UUID
    joined_at: AwareDatetime
    # Joined from users so the member list shows people, not IDs.
    name: str | None = None
    email: str | None = None

class Invitation(Model):
    id: UUID
    group_id: UUID
    invited_user_id: UUID
    invited_by: UUID
    status: str
    created_at: AwareDatetime
    # Joined display names. The invitee is not yet a group member, so the
    # client cannot look up the group or inviter name any other way.
    group_name: str | None = None
    invited_by_name: str | None = None
    invited_user_name: str | None = None

class ArtistPreference(Model):
    id: UUID
    group_id: UUID
    user_id: UUID
    artist_id: UUID
    priority: Literal["must_see", "interested", "skip"]

class SpotifyConnection(Model):
    user_id: UUID
    token_data: str
    updated_at: AwareDatetime

class MapMarker(Model):
    map_id: UUID
    x: float = Field(ge=0, le=1, allow_inf_nan=False, strict=True)
    y: float = Field(ge=0, le=1, allow_inf_nan=False, strict=True)


def decode_marker(value):
    return MapMarker.model_validate_json(value) if isinstance(value, str) else value


class Schedule(Model):
    id: UUID
    group_id: UUID
    name: str
    created_by: UUID
    created_at: AwareDatetime
    is_active: bool
    revision: int = 0
    items: list['ScheduleItem'] | None = None

class ScheduleOption(Model):
    id: UUID
    group_id: UUID
    schedule_id: UUID | None = None
    option_type: str # balanced, max_must_sees, max_together (duplicates are dropped)
    score: float
    details_json: str

class ScheduleDiagnostic(Model):
    code: str
    message: str
    user_id: str | None = None
    performance_id: str | None = None
    artist_id: str | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    duration_minutes: float | None = None
    # Additive fields: requirement conflicts name both sides, and every diagnostic can suggest
    # an input change for the user to make. Nothing is relaxed automatically.
    related_artist_id: str | None = None
    suggestion: str | None = None

class ScheduleItem(Model):
    id: UUID
    schedule_id: UUID
    performance_id: UUID | None = None
    user_id: UUID | None = None
    item_type: str
    start_time: AwareDatetime
    end_time: AwareDatetime
    break_name: str | None = None
    break_location: str | None = None
    marker: MapMarker | None = None
    is_inherited: bool | None = None
    _decode_marker = field_validator('marker', mode='before')(decode_marker)

class SchedulingConstraint(Model):
    id: UUID
    group_id: UUID
    user_id: UUID | None = None
    type: str
    parameters_json: str

class Meetup(Model):
    my_response: Literal['yes', 'no', 'maybe'] | None = None
    accepted_count: int = 0
    member_responses: dict[UUID, Literal['yes', 'no', 'maybe']] = Field(default_factory=dict)
    title: str | None = None
    marker: MapMarker | None = None
    _decode_marker = field_validator("marker", mode="before")(decode_marker)
    id: UUID
    group_id: UUID
    location: str
    meetup_time: AwareDatetime
    created_by: UUID
    status: str

class MeetupResponse(Model):
    meetup_id: UUID
    user_id: UUID
    response: str

class MeetupProposalVote(Model):
    user_id: UUID
    user_name: str
    response: Literal['pending', 'accepted', 'rejected']
    note: str | None = None
    responded_at: AwareDatetime | None = None

class MeetupChangeProposal(Model):
    original_marker: MapMarker | None = None
    proposed_marker: MapMarker | None = None
    _decode_markers = field_validator("original_marker", "proposed_marker", mode="before")(decode_marker)
    id: UUID
    group_id: UUID
    meetup_id: UUID
    proposed_by: UUID
    proposed_by_name: str
    original_location: str
    original_meetup_time: AwareDatetime
    proposed_location: str
    proposed_meetup_time: AwareDatetime
    status: Literal['pending', 'accepted', 'rejected', 'superseded']
    created_at: AwareDatetime
    resolved_at: AwareDatetime | None = None
    votes: list[MeetupProposalVote]
    is_current: bool
