import secrets
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Optional
import bcrypt
import jwt

from app.config import BACKEND_DIR, get_settings

SECRET_FILE = BACKEND_DIR / ".jwt_secret"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 300

@lru_cache
def get_jwt_secret() -> str:
    """settings.jwt_secret, else the per-install secret file, generated on first use."""
    if get_settings().jwt_secret:
        return get_settings().jwt_secret
    if SECRET_FILE.exists():
        stored = SECRET_FILE.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    secret = secrets.token_urlsafe(48)
    SECRET_FILE.write_text(secret, encoding="utf-8")
    return secret

# bcrypt directly, not passlib: passlib 1.7.4 is unmaintained and its bcrypt
# backend self-test crashes against bcrypt>=4.0's stricter 72-byte password check
def verify_password(plain_password, hashed_password):
    return bcrypt.checkpw(plain_password.encode(), hashed_password.encode())

def get_password_hash(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, get_jwt_secret(), algorithm=ALGORITHM)
    return encoded_jwt
