"""Festival image validation and meetup marker revision checks."""
from io import BytesIO

from fastapi import HTTPException
from PIL import Image, ImageOps

MAX_MAP_BYTES = 5 * 1024 * 1024
MAX_DIMENSION = 4096
CONTENT_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png"}


def normalize_map(data):
    try:
        with Image.open(BytesIO(data), formats=list(CONTENT_TYPES)) as image:
            fmt = image.format
            if max(image.size) > MAX_DIMENSION or getattr(image, "is_animated", False):
                raise HTTPException(422, "Choose a static map no larger than 4096 pixels on either side")
            image.verify()
        with Image.open(BytesIO(data), formats=[fmt]) as image:
            image.load()
            if image.getexif().get(274, 1) == 1:
                return data, CONTENT_TYPES[fmt]
            normalized = ImageOps.exif_transpose(image)
            output = BytesIO()
            normalized.save(output, format=fmt, **({"quality": 95} if fmt == "JPEG" else {}))
            if output.tell() > MAX_MAP_BYTES:
                raise HTTPException(413, "The normalized map exceeds 5 MB")
            return output.getvalue(), CONTENT_TYPES[fmt]
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Choose a valid JPEG or PNG festival map") from exc


def current_map_id(db, group_id):
    row = db.execute(
        """SELECT m.id FROM festival_maps m JOIN groups g ON g.festival_id=m.festival_id
           WHERE g.id=? ORDER BY m.rowid DESC LIMIT 1""", (str(group_id),)
    ).fetchone()
    return row["id"] if row else None


def validate_marker(db, group_id, marker):
    if marker is None:
        return None
    if current_map_id(db, group_id) != str(marker.map_id):
        raise HTTPException(422, "Select a marker on the current map for this festival")
    return marker.model_dump_json()
