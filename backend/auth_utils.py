import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from . import config

def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return base64.b64encode(salt + digest).decode()

def verify_password(password, encoded):
    try:
        raw = base64.b64decode(encoded, validate=True)
        return len(raw) == 80 and hmac.compare_digest(raw[16:], hashlib.scrypt(password.encode(), salt=raw[:16], n=16384, r=8, p=1))
    except (ValueError, TypeError):
        return False

def secret():
    if len(config.TOKEN_SECRET) < 32:
        raise RuntimeError("SETSYNC_TOKEN_SECRET must contain at least 32 characters")
    return config.TOKEN_SECRET

def create_token(user_id, expires_minutes=60):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=expires_minutes)}, secret(), algorithm="HS256")

def validate_token(token):
    return jwt.decode(token, secret(), algorithms=["HS256"], options={"require": ["sub", "iat", "exp"]})["sub"]
