import pytest

from backend.database import transaction
from backend.scheduling_engine import detect_conflicts
from .test_scheduling import ALEX, BASE, ECHO_SET, JORDAN, NOVA_SET, as_user, item, rows


@pytest.fixture
def schedule_id(as_user):
    organizer = as_user(ALEX)
    schedule = organizer.post(f"{BASE}/schedules", json={"name": "Manual plan"}).raise_for_status().json()
    organizer.patch(f"{BASE}/schedules/{schedule['id']}", json={"is_active": True}).raise_for_status()
    return schedule["id"]


@pytest.mark.parametrize("arrival, departure", [
    ("14:00", "15:00"),
    ("14:15", "15:00"),
    ("14:00", "14:40"),
    ("14:15", "14:40"),
    ("14:15", "14:20"),
])
def test_personal_valid_windows_persist(as_user, schedule_id, db_path, arrival, departure):
    caller = as_user(JORDAN)
    path = f"{BASE}/personal-schedule"
    official = rows(db_path, "SELECT start_time,end_time FROM performances WHERE id=?", (NOVA_SET,))
    updated = caller.patch(path, json={"items": [item(schedule_id, NOVA_SET, arrival, departure)]})
    saved = updated.raise_for_status().json()
    assert saved[0]["start_time"] == f"2026-11-12T{arrival}:00Z"
    assert saved[0]["end_time"] == f"2026-11-12T{departure}:00Z"
    assert caller.get(path).json() == saved
    assert rows(db_path, "SELECT start_time,end_time FROM performances WHERE id=?", (NOVA_SET,)) == official


@pytest.mark.parametrize("arrival, departure", [
    ("13:59", "14:40"),
    ("14:30", "15:01"),
    ("14:40", "14:40"),
    ("14:45", "14:20"),
])
def test_personal_invalid_windows_leave_previous_plan(as_user, schedule_id, arrival, departure):
    caller = as_user(JORDAN)
    path = f"{BASE}/personal-schedule"
    saved = caller.patch(path, json={"items": [item(schedule_id, NOVA_SET)]}).raise_for_status().json()
    response = caller.patch(path, json={"items": [item(schedule_id, NOVA_SET, arrival, departure)]})
    assert response.status_code == 422
    assert caller.get(path).json() == saved
    assert len(caller.get(path + "/history").json()) == 1


def test_overnight_attendance_uses_absolute_times(as_user, schedule_id, db_path):
    # Local Detroit time crosses midnight even though the UTC date stays the same.
    with transaction(db_path) as db:
        db.execute("UPDATE performances SET start_time=?, end_time=? WHERE id=?",
                   ("2026-11-13T04:35:17Z", "2026-11-13T05:17:00Z", NOVA_SET))
    caller = as_user(JORDAN)
    path = f"{BASE}/personal-schedule"
    attendance = item(schedule_id, NOVA_SET)
    attendance.update(start_time="2026-11-12T23:55:00-05:00", end_time="2026-11-13T00:10:00-05:00")
    updated = caller.patch(path, json={"items": [attendance]}).raise_for_status().json()
    assert caller.get(path).json() == updated
    assert updated[0]["start_time"] == "2026-11-13T04:55:00Z"
    assert updated[0]["end_time"] == "2026-11-13T05:10:00Z"


def test_official_overlap_is_valid_when_actual_windows_allow_travel(as_user, schedule_id):
    caller = as_user(JORDAN)
    path = f"{BASE}/personal-schedule"
    first = item(schedule_id, NOVA_SET, "14:00", "14:20")
    second = item(schedule_id, ECHO_SET, "14:35", "14:55")
    saved = caller.patch(path, json={"items": [first, second]}).raise_for_status().json()
    first_edit = {**first, "end_time": "2026-11-12T14:40:00Z"}
    failure = caller.patch(path, json={"items": [first_edit, second]})
    assert failure.status_code == 422
    assert "overlap" in failure.json()["message"]
    assert caller.get(path).json() == saved

    walking_rows = [{**first, "stage_id": "grove"},
                    {**second, "stage_id": "canopy", "start_time": "2026-11-12T14:25:00Z"}]
    assert [issue["type"] for issue in detect_conflicts(walking_rows, walking_minutes=10)] == ["walking"]
