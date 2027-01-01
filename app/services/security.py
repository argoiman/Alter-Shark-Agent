import base64
import hashlib
import hmac
import secrets
import time

from app.config import require


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt, digest = (stored or "").split("$", 2)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000)
    return hmac.compare_digest(dk.hex(), digest)


def new_token() -> str:
    return secrets.token_urlsafe(48)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def otp_code() -> str:
    alfabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alfabet) for _ in range(6))


def same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


def sign_download(file_id: int, ttl: int = 600) -> str:
    """Tautan unduh sementara supaya token login tidak pernah masuk ke URL."""
    exp = int(time.time()) + ttl
    msg = f"{file_id}.{exp}"
    mac = hmac.new(require("APP_SECRET").encode(), msg.encode(), hashlib.sha256).digest()
    return f"{msg}.{base64.urlsafe_b64encode(mac).decode().rstrip('=')}"


def read_download(token: str) -> int | None:
    try:
        file_id, exp, sig = token.split(".")
        msg = f"{file_id}.{exp}"
        mac = hmac.new(require("APP_SECRET").encode(), msg.encode(), hashlib.sha256).digest()
        if not same(sig, base64.urlsafe_b64encode(mac).decode().rstrip("=")):
            return None
        return int(file_id) if int(exp) >= time.time() else None
    except ValueError:
        return None
