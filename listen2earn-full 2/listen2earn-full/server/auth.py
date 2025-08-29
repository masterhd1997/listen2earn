
import os, time, jwt
from passlib.hash import bcrypt
from fastapi import HTTPException
from typing import Optional

SECRET = os.getenv("SECRET_KEY", "dev")

def hash_pw(pw: str) -> str:
    return bcrypt.hash(pw)

def check_pw(pw: str, hashed: str) -> bool:
    return bcrypt.verify(pw, hashed)

def create_token(user_id: int, is_admin: bool = False) -> str:
    payload = {"sub": user_id, "adm": is_admin, "exp": int(time.time()) + 86400*7}
    return jwt.encode(payload, SECRET, algorithm="HS256")

def parse_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET, algorithms=["HS256"])
    except Exception:
        raise HTTPException(401, "invalid token")
