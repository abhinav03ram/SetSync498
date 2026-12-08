"""Persisted proposal workflow using real bearer auth and SQLite (no auth overrides)."""
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.auth_utils import create_token
from backend.database import initialize, transaction
from backend.main import app
from backend.seed import seed, uid

BASE = f'/api/v1/groups/{uid(50)}'
OLD = '2026-11-12T20:00:00+00:00'
NEW = '2026-11-12T20:30:00+00:00'

@pytest.fixture
def api(client, db_path):
    seed(db_path)
    with transaction(db_path) as db:
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (uid(99), "Outsider", "outsider@example.com", "unused", OLD))
    def call(method, path, user=1, **kwargs):
        return client.request(method, path, headers={'Authorization': f'Bearer {create_token(uid(user))}'}, **kwargs)
    return call


def meetup(api):
    response = api('POST', BASE + '/meetups', json={'location': 'Fountain east', 'meetup_time': OLD})
    assert response.status_code == 200, response.text
    return response.json()


def propose(api, current):
    response = api('POST', BASE + f"/meetups/{current['id']}/proposals", user=2,
                   json={'location': 'Main Entrance', 'meetup_time': NEW})
    assert response.status_code == 200, response.text
    return response.json()


def reply(api, proposal, user, value, **extra):
    return api('POST', BASE + f"/meetup-proposals/{proposal['id']}/respond", user=user,
               json={'response': value, **extra})


def current_meetup(api, ident):
    return next(row for row in api('GET', BASE + '/meetups').json() if row['id'] == ident)


def test_reject_sams_change_keeps_original_and_attendance(api, db_path):
    original = meetup(api)
    api('POST', BASE + f"/meetups/{original['id']}/respond", json={'response': 'yes'})
    proposal = propose(api, original)
    assert proposal['status'] == 'pending'
    assert current_meetup(api, original['id']) == {**original, 'my_response': 'yes', 'accepted_count': 1, 'member_responses': {original['created_by']: 'yes'}}
    rejected = reply(api, proposal, 1, 'rejected', note='Fountain is closer to Echo')
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()['status'] == 'rejected'
    assert current_meetup(api, original['id']) == {**original, 'my_response': 'yes', 'accepted_count': 1, 'member_responses': {original['created_by']: 'yes'}}
    assert next(v for v in rejected.json()['votes'] if v['user_id'] == uid(1))['note'] == 'Fountain is closer to Echo'
    with transaction(db_path) as db:
        assert db.execute('SELECT response FROM meetup_responses WHERE meetup_id=?', (original['id'],)).fetchone()[0] == 'yes'
    # Reopening the app/API still reads the persisted rejection, not a UI flag.
    with TestClient(app) as reopened:
        rows = reopened.get(BASE + '/meetup-proposals', headers={'Authorization': f'Bearer {create_token(uid(3))}'}).json()
        assert next(p for p in rows if p['id'] == proposal['id'])['status'] == 'rejected'


def test_only_unanimous_acceptance_applies_change_and_resets_attendance(api, db_path):
    original = meetup(api)
    api('POST', BASE + f"/meetups/{original['id']}/respond", json={'response': 'yes'})
    proposal = propose(api, original)
    for user in (1,3):
        response = reply(api, proposal, user, 'accepted')
        assert response.json()['status'] == 'pending'
        assert current_meetup(api, original['id']) == {**original, 'my_response': 'yes', 'accepted_count': 1, 'member_responses': {original['created_by']: 'yes'}}
    final = reply(api, proposal, 4, 'accepted')
    assert final.json()['status'] == 'accepted'
    changed = current_meetup(api, original['id'])
    assert changed['location'] == 'Main Entrance'
    assert changed['my_response'] is None and changed['accepted_count'] == 0
    assert datetime.fromisoformat(changed['meetup_time']) == datetime.fromisoformat(NEW)
    with transaction(db_path) as db:
        assert db.execute('SELECT count(*) FROM meetup_responses WHERE meetup_id=?', (original['id'],)).fetchone()[0] == 0


def test_terminal_votes_are_immutable_and_retries_idempotent(api):
    proposal = propose(api, meetup(api))
    assert reply(api, proposal, 1, 'rejected').status_code == 200
    assert reply(api, proposal, 1, 'rejected').status_code == 200
    assert reply(api, proposal, 1, 'accepted').status_code == 409
    assert reply(api, proposal, 3, 'accepted').status_code == 409


def test_one_pending_proposal_and_no_direct_edit_bypass(api):
    original = meetup(api)
    proposal = propose(api, original)
    duplicate = api('POST', BASE + f"/meetups/{original['id']}/proposals", user=3, json={'location': 'Elsewhere'})
    assert duplicate.status_code == 409
    assert api('PATCH', BASE + f"/meetups/{original['id']}", json={'location': 'Bypass'}).status_code == 409
    assert current_meetup(api, original['id']) == original
    assert reply(api, proposal, 1, 'rejected').status_code == 200
    assert api('POST', BASE + f"/meetups/{original['id']}/proposals", user=3, json={'location': 'Elsewhere'}).status_code == 200


def test_outsiders_and_other_groups_cannot_read_or_vote(api):
    original = meetup(api); proposal = propose(api, original)
    assert api('GET', BASE + '/meetup-proposals', user=99).status_code == 403
    assert api('POST', BASE + f"/meetups/{original['id']}/proposals", user=99, json={'location': 'Bad'}).status_code == 403
    assert reply(api, proposal, 99, 'rejected').status_code == 403
    other = api('POST', '/api/v1/groups', user=4, json={'name': 'Other crew', 'festival_id': uid(10)}).json()
    cross = api('POST', f"/api/v1/groups/{other['id']}/meetup-proposals/{proposal['id']}/respond", user=4, json={'response': 'accepted'})
    assert cross.status_code == 404


def test_cancelling_meetup_supersedes_pending_proposal(api):
    original = meetup(api); proposal = propose(api, original)
    assert api('PATCH', BASE + f"/meetups/{original['id']}", json={'status': 'cancelled'}).status_code == 200
    assert reply(api, proposal, 1, 'accepted').status_code == 409
    listed = api('GET', BASE + '/meetup-proposals').json()
    assert listed[0]['status'] == 'superseded'


def test_membership_change_requires_new_proposal(api):
    original = meetup(api); proposal = propose(api, original)
    assert api('DELETE', BASE + f'/members/{uid(4)}').status_code == 200
    assert reply(api, proposal, 1, 'accepted').status_code == 409
    replacement = api('POST', BASE + f"/meetups/{original['id']}/proposals", json={'location': 'New proposal'})
    assert replacement.status_code == 200
    assert len(replacement.json()['votes']) == 3
    old = next(row for row in api('GET', BASE + '/meetup-proposals').json() if row['id'] == proposal['id'])
    assert old['status'] == 'superseded'


def test_changed_baseline_is_never_overwritten_by_stale_acceptance(api, db_path):
    original = meetup(api); proposal = propose(api, original)
    with transaction(db_path) as db:
        db.execute('UPDATE meetups SET location=? WHERE id=?', ('Already changed', original['id']))
    assert reply(api, proposal, 1, 'accepted').status_code == 409
    assert current_meetup(api, original['id'])['location'] == 'Already changed'


@pytest.mark.parametrize('body', [{}, {'location': '  '}, {'location': 'Fountain east'}, {'meetup_time': '2026-11-12T20:30:00'}])
def test_proposal_validation(api, body):
    original = meetup(api)
    assert api('POST', BASE + f"/meetups/{original['id']}/proposals", json=body).status_code == 422


def test_attendance_response_is_not_a_proposal_vote(api):
    original = meetup(api); proposal = propose(api, original)
    api('POST', BASE + f"/meetups/{original['id']}/respond", json={'response': 'no'})
    assert api('GET', BASE + '/meetup-proposals').json()[0]['status'] == 'pending'
    assert reply(api, proposal, 1, 'yes').status_code == 422


def test_concurrent_votes_cannot_accept_after_rejection(api):
    original = meetup(api); proposal = propose(api, original)
    def vote(user, response):
        with TestClient(app) as client:
            return client.post(BASE + f"/meetup-proposals/{proposal['id']}/respond",
                               headers={'Authorization': f'Bearer {create_token(uid(user))}'}, json={'response': response})
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda args: vote(*args), [(1,'rejected'), (3,'accepted'), (4,'accepted')]))
    assert all(r.status_code in (200,409) for r in responses)
    assert api('GET', BASE + '/meetup-proposals').json()[0]['status'] == 'rejected'
    assert current_meetup(api, original['id']) == original


def test_additive_schema_upgrade_preserves_existing_data(tmp_path):
    path = tmp_path / 'old.db'
    old_schema = Path('backend/schema.sql').read_text().split('-- Additive migration:')[0]
    with sqlite3.connect(path) as db:
        db.executescript(old_schema)
        db.execute("INSERT INTO artists VALUES ('existing','Keep me',NULL)")
    initialize(path); initialize(path)
    with transaction(path) as db:
        assert db.execute("SELECT name FROM artists WHERE id='existing'").fetchone()[0] == 'Keep me'
        assert db.execute("SELECT name FROM sqlite_master WHERE name='meetup_proposal_votes'").fetchone()
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
