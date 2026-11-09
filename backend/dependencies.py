import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .database import transaction
from .auth_utils import validate_token

bearer = HTTPBearer(auto_error=False)
def get_db():
    with transaction() as db:
        yield db

def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db=Depends(get_db)):
    try:
        if credentials is None:
            raise ValueError()
        user_id = validate_token(credentials.credentials)
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "Invalid or missing bearer token")
    user = db.execute("SELECT id,name,email,created_at FROM users WHERE id=?", (user_id,)).fetchone()
    if user is None:
        raise HTTPException(401, "Unknown user")
    return dict(user)

def require_member(group_id: str, user=Depends(current_user), db=Depends(get_db)):
    if not db.execute("SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (group_id, user["id"])).fetchone():
        raise HTTPException(403, "Group membership required")
    return user

def require_creator(group_id: str, user=Depends(require_member), db=Depends(get_db)):
    if not db.execute("SELECT 1 FROM groups WHERE id=? AND creator_id=?", (group_id, user["id"])).fetchone():
        raise HTTPException(403, "Group creator required")
    return user
