import pytest
import jwt
from backend.auth_utils import hash_password, verify_password, create_token, validate_token
from backend.dependencies import current_user, require_member, require_creator
from backend.database import transaction
from backend.seed import seed, uid
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

def test_passwords():
    hashed = hash_password("correct")
    assert verify_password("correct", hashed)
    assert not verify_password("wrong", hashed)
    assert not verify_password("correct", "invalid")
    assert hashed != hash_password("correct")

def test_tokens(db_path):
    token = create_token(uid(1))
    assert validate_token(token) == uid(1)
    with pytest.raises(jwt.PyJWTError):
        validate_token(token+"bad")
    with pytest.raises(jwt.ExpiredSignatureError):
        validate_token(create_token(uid(1), -1))

def test_permissions(db_path):
    seed(db_path)
    with transaction(db_path) as db:
        user = current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=create_token(uid(1))), db)
        assert require_member(uid(50), user, db) == user
        assert require_creator(uid(50), user, db) == user
        with pytest.raises(HTTPException):
            require_member(uid(999), user, db)
        with pytest.raises(HTTPException):
            require_creator(uid(50), {"id": uid(2)}, db)
        with pytest.raises(HTTPException):
            current_user(None, db)
