"""The parameters each constraint type takes, and the check that enforces them."""
from uuid import UUID
from fastapi import HTTPException
from pydantic import AwareDatetime, Field, ValidationError
from .models import Model


class ArtistParams(Model):
    artist_id: UUID


class StageParams(Model):
    stage_id: UUID


class BreakParams(Model):
    start: AwareDatetime
    end: AwareDatetime
    duration_minutes: int = Field(gt=0)
    label: str | None = None


class TimeWindowParams(Model):
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None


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


def validate_constraint(constraint_type, parameters_json):
    """Check parameters_json against its type's model and return it as normalized JSON. 422 if it does not fit."""
    model = PARAMETER_MODELS.get(constraint_type)
    if model is None:
        raise HTTPException(422, f"Unknown constraint type '{constraint_type}'")
    try:
        params = model.model_validate_json(parameters_json)
    except ValidationError as error:
        first = error.errors()[0]
        raise HTTPException(422, f"Invalid {constraint_type} parameters: {first['msg']}")
    return params.model_dump_json()
