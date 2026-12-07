"""The constraint types and the parameter keys each one needs."""
from fastapi import HTTPException

REQUIRED_KEYS = {
    "required_artist": ["artist_id"],
    "excluded_artist": ["artist_id"],
    "preferred_stage": ["stage_id"],
    "break": ["start", "end", "duration_minutes"],
    "time_window": [],
    "togetherness": [],
    "max_walking_time": [],
    "meetup": ["location", "time"],
}


def validate_constraint(constraint_type, params):
    """422 unless the type is known and `params` (a dict) has every key that type needs."""
    required = REQUIRED_KEYS.get(constraint_type)
    if required is None:
        raise HTTPException(422, f"Unknown constraint type '{constraint_type}'")
    for key in required:
        if key not in params:
            raise HTTPException(422, f"A {constraint_type} constraint needs '{key}'")
