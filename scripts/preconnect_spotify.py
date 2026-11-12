#!/usr/bin/env python3
"""Authorize once on the Mac; reuse the encrypted connection in the phone app.

Uses the real local API and real Spotify consent. Never seeds invented tokens.
The SetSync account used here must be the same account used on the phone.
"""
# Optional demo/recording helper; app import persistence does not depend on this script.
import argparse
import getpass
import sys
import time
import webbrowser
from urllib.parse import urlparse, parse_qs
import httpx


def prepare(api_url, email, password, reconnect=False, open_browser=webbrowser.open,
            timeout=180, client=None):
    url = urlparse(api_url)
    if url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Run this helper on the Mac against its loopback HTTP API.')
    own_client = client is None
    client = client or httpx.Client(base_url=api_url.rstrip('/') + '/', timeout=20)
    try:
        response = client.post('auth/login', json={'email': email, 'password': password})
        response.raise_for_status()
        auth = response.json()
        client.headers['Authorization'] = 'Bearer ' + auth['access_token']
        response = client.get('spotify/status'); response.raise_for_status()
        if reconnect or not response.json()['connected']:
            response = client.get('spotify/connect'); response.raise_for_status()
            authorization = response.json()['authorization_url']
            query = parse_qs(urlparse(authorization).query)
            redirect = urlparse(query.get('redirect_uri', [''])[0])
            api_origin = urlparse(str(client.base_url))
            if (redirect.scheme != 'http' or redirect.hostname not in ('127.0.0.1','localhost','::1')
                    or redirect.port != api_origin.port or redirect.path != api_origin.path.rstrip('/') + '/spotify/callback'):
                raise ValueError('Set SETSYNC_SPOTIFY_REDIRECT_URI to the loopback /api/v1/spotify/callback URL and restart the backend before using this helper.')
            if redirect.hostname == 'localhost':
                raise ValueError('Register/use 127.0.0.1 rather than localhost for Spotify redirects.')
            print('Approve Spotify access in the Mac browser. Do not restart the backend during authorization.')
            if not open_browser(authorization):
                raise ValueError('Could not open the browser. Run the helper from an interactive Mac terminal.')
            deadline = time.monotonic() + timeout
            while True:
                response = client.get('spotify/status'); response.raise_for_status()
                if response.json()['connected']:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('No authorization saved. Check the browser result and Spotify redirect/user allowlist.')
                time.sleep(1)
        # Verify with an actual provider-backed request, not merely a DB row.
        response = client.get('spotify/artists'); response.raise_for_status()
        artists = response.json()
        print(f"Spotify API verified: {len(artists)} artist records retrieved for SetSync user {auth['user']['email']}.")
        print('Sign into this same SetSync user on the phone and open Spotify. No new browser login is needed.')
        return artists
    finally:
        if own_client:
            client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--email', required=True, help='Existing SetSync login email, not necessarily the Spotify email')
    parser.add_argument('--api-url', default='http://127.0.0.1:8000/api/v1/')
    parser.add_argument('--reconnect', action='store_true', help='Request fresh Spotify consent even when a connection is stored')
    args = parser.parse_args()
    try:
        prepare(args.api_url, args.email, getpass.getpass('SetSync password: '), args.reconnect)
    except (httpx.HTTPError, ValueError, TimeoutError, KeyError) as error:
        # Do not print responses, tokens or password-bearing request bodies.
        if isinstance(error, httpx.HTTPStatusError):
            print(f'API request failed ({error.response.status_code}). Check the backend log and account/Spotify configuration.', file=sys.stderr)
        else:
            print(str(error), file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
