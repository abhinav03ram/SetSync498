"""Which stages and performances a group sees at its festival.

A festival's published (seeded) rows have group_id NULL and are shared by every
group. Rows a group adds carry that group's id and are visible to it alone, so
one group's additions never change another group's lineup or schedules.
"""


def visible(alias):
    """SQL condition: the row is published or belongs to the group bound as the next `?`.

    Bind None to see published rows only.
    """
    return f"({alias}.group_id IS NULL OR {alias}.group_id=?)"
