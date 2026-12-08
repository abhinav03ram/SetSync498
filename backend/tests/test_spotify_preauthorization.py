import logging
import time
from urllib.parse import quote
import httpx
import pytest
from backend import festivals
from backend.database import transaction
from backend.seed import seed, uid
from backend.dependencies import current_user
from scripts.preconnect_spotify import prepare

@pytest.fixture
def signed(client, db_path):
    seed(db_path)
    client.app.dependency_overrides[current_user] = lambda: {'id': uid(1)}
    yield client
    client.app.dependency_overrides.clear()


def save(db_path, **overrides):
    tokens = {'access_token': 'private-access', 'refresh_token': 'private-refresh', 'expires_at': time.time()+3600}
    tokens.update(overrides)
    with transaction(db_path) as db:
        festivals._store_tokens(db, uid(1), tokens)


def test_saved_connection_status_does_not_expose_tokens(signed, db_path):
    assert signed.get('/api/v1/spotify/status').json() == {'connected': False}
    save(db_path)
    response = signed.get('/api/v1/spotify/status')
    assert response.json() == {'connected': True}
    assert 'private' not in response.text
    assert 'token' not in response.text


def test_expired_tokens_can_be_reused_only_with_refresh_token(signed, db_path):
    save(db_path, expires_at=0)
    assert signed.get('/api/v1/spotify/status').json() == {'connected': True}
    save(db_path, expires_at=0, refresh_token=None)
    assert signed.get('/api/v1/spotify/status').json() == {'connected': False}


def test_connection_status_is_user_scoped(signed, db_path):
    save(db_path)
    signed.app.dependency_overrides[current_user] = lambda: {'id': uid(2)}
    assert signed.get('/api/v1/spotify/status').json() == {'connected': False}


def test_recommendations_keep_festival_ids_and_exclude_other_accounts_taste(signed, db_path, monkeypatch):
    save(db_path)
    with transaction(db_path) as db:
        festivals._sync_artists(db, [{'id': '1'*22, 'name': 'Nova'}])
    monkeypatch.setattr(festivals, '_spotify_api_get', lambda *a, **kw: {'items': [{'id':'2'*22, 'name':'Echo'}]})
    response = signed.get('/api/v1/spotify/recommendations', params={'festival_id':uid(10)})
    assert response.status_code == 200, response.text
    assert response.json() == [{'id':uid(31), 'name':'Echo', 'spotify_id':'2'*22}]


def test_provider_api_logging_records_path_and_status_without_credentials(monkeypatch, caplog):
    monkeypatch.setattr(festivals.httpx, 'get', lambda *a, **kw: httpx.Response(200, json={'items':[]}, request=httpx.Request('GET','https://api.spotify.com/v1/me/top/artists')))
    with caplog.at_level(logging.INFO, logger='uvicorn.error'):
        festivals._spotify_api_get('/me/top/artists', 'never-log-this-token')
    assert 'Spotify Web API GET /me/top/artists -> 200' in caplog.text
    assert 'never-log-this-token' not in caplog.text


@pytest.mark.parametrize('already_linked', [True,False])
def test_mac_helper_reuses_or_authorizes_then_verifies_api(already_linked, capsys):
    state = {'linked':already_linked, 'opened':False}
    paths = []
    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith('auth/login'):
            return httpx.Response(200,json={'access_token':'private-app-session','user':{'email':'alex@example.com'}})
        assert request.headers['Authorization'] == 'Bearer private-app-session'
        if request.url.path.endswith('spotify/status'):
            return httpx.Response(200,json={'connected':state['linked']})
        if request.url.path.endswith('spotify/connect'):
            redirect = quote('http://127.0.0.1:8000/api/v1/spotify/callback',safe='')
            return httpx.Response(200,json={'authorization_url':'https://accounts.spotify.com/authorize?redirect_uri='+redirect})
        assert request.url.path.endswith('spotify/artists')
        return httpx.Response(200,json=[{'id':'artist','name':'Real API fixture'}])
    def open_browser(url):
        state['opened']=True; state['linked']=True; return True
    with httpx.Client(base_url='http://127.0.0.1:8000/api/v1/',transport=httpx.MockTransport(handler)) as client:
        result = prepare(str(client.base_url),'alex@example.com','private-password',client=client,open_browser=open_browser)
    assert len(result)==1
    assert state['opened'] is not already_linked
    assert paths[-1].endswith('spotify/artists')
    output=capsys.readouterr().out
    assert 'private-password' not in output and 'private-app-session' not in output


def test_mac_helper_rejects_nonlocal_credentials_target():
    with pytest.raises(ValueError,match='loopback'):
        prepare('https://remote.example/api/v1/','alex@example.com','password')


def test_import_collection_is_explicit_persistent_idempotent_and_user_scoped(signed, db_path, monkeypatch):
    save(db_path)
    item = {'id': '3'*22, 'name': 'Real favorite'}
    monkeypatch.setattr(
        festivals,
        '_spotify_api_get',
        lambda path, *a, **kw: {'items': [item]} if path == '/me/top/artists' else {'artists': [item]},
    )
    assert signed.get('/api/v1/spotify/artists').status_code == 200
    assert signed.get('/api/v1/spotify/imported').json() == []
    response = signed.post('/api/v1/spotify/import', json={'artist_ids': [item['id']]})
    assert response.status_code == 200, response.text
    assert signed.get('/api/v1/spotify/imported').json() == response.json()
    assert signed.post('/api/v1/spotify/import', json={'artist_ids': [item['id']]}).status_code == 200
    assert len(signed.get('/api/v1/spotify/imported').json()) == 1
    with transaction(db_path) as db:
        assert db.execute('SELECT count(*) FROM performances WHERE festival_id=?', (uid(10),)).fetchone()[0] == 7
        assert db.execute('SELECT count(*) FROM artist_preferences').fetchone()[0] == 28
    signed.app.dependency_overrides[current_user] = lambda: {'id': uid(2)}
    assert signed.get('/api/v1/spotify/imported').json() == []


def test_recommendations_match_provider_id_when_artist_name_changes(signed, db_path, monkeypatch):
    save(db_path)
    with transaction(db_path) as db:
        db.execute('UPDATE artists SET spotify_id=? WHERE id=?', ('4'*22, uid(30)))
    monkeypatch.setattr(festivals, '_spotify_api_get', lambda *a, **kw: {'items': [{'id': '4'*22, 'name': 'New name'}]})
    response = signed.get('/api/v1/spotify/recommendations', params={'festival_id': uid(10)})
    assert response.status_code == 200
    assert [a['id'] for a in response.json()] == [uid(30)]


def test_saved_imports_survive_restart_and_authorization_reset(signed, db_path, monkeypatch):
    from backend.database import initialize
    save(db_path)
    items = {'5'*22: {'id': '5'*22, 'name': 'First artist'},
             '6'*22: {'id': '6'*22, 'name': 'Second artist'}}

    def provider(path, access_token=None, params=None, **kwargs):
        assert path == '/artists'
        # festivals._spotify_api_get receives params positionally.
        ids = (params or kwargs.get('params') or {}).get('ids')
        assert isinstance(ids, str)
        return {'artists': [items[provider_id] for provider_id in ids.split(',') if provider_id in items]}

    monkeypatch.setattr(festivals, '_spotify_api_get', provider)
    for provider_id in items:
        response = signed.post('/api/v1/spotify/import', json={'artist_ids': [provider_id]})
        assert response.status_code == 200, response.text
    saved = signed.get('/api/v1/spotify/imported').json()
    assert len(saved) == 2
    with transaction(db_path) as db:
        db.execute('DELETE FROM spotify_connections WHERE user_id=?', (uid(1),))
    initialize(db_path)  # Same startup migration used when the backend restarts.
    def unexpected_provider_call(*args, **kwargs):
        pytest.fail('Reading saved imports must not call Spotify')
    monkeypatch.setattr(festivals, '_spotify_api_get', unexpected_provider_call)
    assert signed.get('/api/v1/spotify/status').json() == {'connected': False}
    assert signed.get('/api/v1/spotify/imported').json() == saved
