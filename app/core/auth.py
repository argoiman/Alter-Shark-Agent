import os
import hmac
import hashlib
import secrets
from fastapi import Request, HTTPException
from app.models.database import ambil_user_dari_session, init_db


def hash_password(password: str) -> str:
    """Membuat hash password PBKDF2-HMAC-SHA256 dengan salt acak."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Memverifikasi password terhadap hash PBKDF2-HMAC-SHA256."""
    if not stored_hash or "$" not in stored_hash:
        return False
    try:
        algo, salt, hex_digest = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


def _ekstrak_bearer_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.query_params.get("token", "").strip()


def get_current_user(request: Request) -> dict:
    """Dependency FastAPI untuk memvalidasi Bearer session token dari Web Command Center."""
    init_db()
    token = _ekstrak_bearer_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sesi login diperlukan.")
    user = ambil_user_dari_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Sesi tidak valid atau sudah kedaluwarsa.")
    from app.models.extra import q, siapkan
    siapkan()
    if q("SELECT 1 FROM users WHERE id=%s AND suspended", (user["id"],)):
        raise HTTPException(status_code=401, detail="Sesi tidak valid.")
    return user


def require_owner(request: Request) -> dict:
    """Dependency khusus Owner. Jika Member mencoba mengakses endpoint Owner, balas Disguised 404 Not Found."""
    user = get_current_user(request)
    if user.get("role") != "owner":
        raise HTTPException(status_code=404, detail="Not Found")
    return user
