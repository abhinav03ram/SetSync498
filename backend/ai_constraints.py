"""Constraint types, their parameter shapes, and validation against a festival."""
from uuid import UUID
from pydantic import AwareDatetime, Field, ValidationError, model_validator
from .models import Model
from . import scheduling_engine
from .lineup import visible


class ConstraintError(ValueError):
    pass


def festival_zone(festival):
    """The zone the festival takes place in; clock times people type are read in it."""
    return scheduling_engine.festival_zone(festival["timezone"])


class ArtistParams(Model):
    artist_id: UUID


class StageParams(Model):
    stage_id: UUID


class BreakParams(Model):
    start: AwareDatetime
    end: AwareDatetime
    duration_minutes: int = Field(gt=0)
    label: str | None = None

    @model_validator(mode="after")
    def check_fits(self):
        # The break must fit inside its window.
        window_minutes = (self.end - self.start).total_seconds() / 60
        if window_minutes < self.duration_minutes:
            raise ValueError("break window must be at least as long as the break")
        return self


class TimeWindowParams(Model):
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_order(self):
        if self.start is None and self.end is None:
            raise ValueError("time window needs a start or an end")
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("time window end must be after start")
        return self


class TogethernessParams(Model):
    pass


class WalkingParams(Model):
    # None means "walk as little as possible" with no hard cap.
    max_minutes: int | None = Field(default=None, gt=0)


class MeetupParams(Model):
    location: str = Field(min_length=1)
    time: AwareDatetime


PARAMETER_MODELS = {
    "required_artist": ArtistParams,
    "excluded_artist": ArtistParams,
    "break": BreakParams,
    "time_window": TimeWindowParams,
    "preferred_stage": StageParams,
    "togetherness": TogethernessParams,
    "max_walking_time": WalkingParams,
    "meetup": MeetupParams,
}


def parse_parameters(constraint_type, parameters_json):
    """Turn parameters_json into the typed parameter object for this constraint type."""
    model = PARAMETER_MODELS.get(constraint_type)
    if model is None:
        raise ConstraintError(f"Unknown constraint type '{constraint_type}'")
    try:
        params = model.model_validate_json(parameters_json)
    except ValidationError as error:
        first = error.errors()[0]
        raise ConstraintError(f"Invalid {constraint_type} parameters: {first['msg']}")
    return params


def times_in(params):
    """List the datetimes a parameter object contains."""
    times = []
    for name in ("start", "end", "time"):
        value = getattr(params, name, None)
        if value is not None:
            times.append(value)
    return times


def check_against_festival(db, festival, params, group_id=None):
    """Make sure referenced artists, stages and times are on this group's festival lineup."""
    if isinstance(params, ArtistParams):
        row = db.execute(f"SELECT 1 FROM performances p WHERE p.festival_id=? AND p.artist_id=? AND {visible('p')}", (festival["id"], str(params.artist_id), group_id)).fetchone()
        if row is None:
            raise ConstraintError("That artist is not performing at this group's festival")
    if isinstance(params, StageParams):
        row = db.execute(f"SELECT 1 FROM stages s WHERE s.festival_id=? AND s.id=? AND {visible('s')}", (festival["id"], str(params.stage_id), group_id)).fetchone()
        if row is None:
            raise ConstraintError("That stage is not part of this group's festival")
    if festival["start_date"] is None or festival["end_date"] is None:
        return
    zone = festival_zone(festival)
    for moment in times_in(params):
        day = moment.astimezone(zone).date().isoformat()
        if day < festival["start_date"] or day > festival["end_date"]:
            raise ConstraintError(f"{moment.isoformat()} is outside the festival dates ({festival['start_date']} to {festival['end_date']})")


def validate_constraint(db, festival, constraint_type, parameters_json, group_id=None):
    """Validate a constraint and return its normalized parameters_json string.

    `group_id` adds that group's own sets and stages to the published lineup.
    """
    params = parse_parameters(constraint_type, parameters_json)
    check_against_festival(db, festival, params, group_id)
    return params.model_dump_json()
