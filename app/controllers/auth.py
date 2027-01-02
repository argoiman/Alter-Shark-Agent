import re
import secrets

from app.controllers.base import HttpError, not_found
from app.models import files, records, users
from app.services import discord_guilds, files_service, security, timeutil


def _limit(ctx, name):
    if not records.allow(f"{name}:{ctx.ip()}", 10, 300):
        raise HttpError(429, "Terlalu banyak percobaan. Tunggu beberapa menit.")


def _username(ctx):
    username = ctx.text("username", 30).lower()
    if not re.fullmatch(r"[a-z0-9_.]{3,30}", username):
        raise ValueError("Username 3-30 karakter: huruf, angka, titik, atau garis bawah.")
    return username


def _email(value):
    if not re.fullmatch(r"[a-z0-9._+-]+@gmail\.com", value):
        raise ValueError("Wajib memakai alamat @gmail.com.")
    return value


def _password(ctx, key="password"):
    password = str(ctx.data.get(key) or "")
    if not 8 <= len(password) <= 128:
        raise ValueError("Password minimal 8 karakter.")
    return password


def profile_of(user: dict) -> dict:
    guilds = users.guilds(user["id"])
    return {"id": user["id"], "username": user["username"] or "", "email": user["email"] or "",
            "discord_username": user["discord_username"] if user["discord_user_id"] else "",
            "display_name": user["display_name"], "role": user["role"], "timezone": user["timezone"],
            "has_password": user["has_password"], "servers": guilds, "briefing": user["briefing"], "kota": user["kota"],
            "is_server_owner": any(g["is_owner"] for g in guilds)}


def _session(user_id, action):
    records.audit(user_id, action)
    token = users.open_session(user_id)
    return {"token": token, "user": profile_of(users.get(user_id))}


def register(ctx):
    _limit(ctx, "register")
    username, password = _username(ctx), _password(ctx)
    email = _email(ctx.text("email", 200).lower())
    if users.taken(username, email):
        raise ValueError("Username atau Gmail sudah dipakai.")
    user = users.create(username, email, security.hash_password(password), username)
    return _session(user["id"], "daftar")


def login(ctx):
    _limit(ctx, "login")
    password = str(ctx.data.get("password") or "")
    for row in users.candidates(ctx.text("identity", 200)):
        if security.verify_password(password, row.get("password_hash")):
            if not row["is_active"]:
                raise HttpError(401, "Akun sedang dinonaktifkan.")
            return _session(row["id"], "login")
    raise HttpError(401, "Username/Gmail atau password salah.")


_BAD_OTP = "Kode OTP salah atau sudah kedaluwarsa."


def _ticket(ctx):
    _limit(ctx, "otp")
    ticket = users.use_otp(ctx.text("discord_username", 100), ctx.text("code", 12))
    if not ticket:
        raise HttpError(401, _BAD_OTP)
    return ticket


def _account_of(ticket):
    user = users.from_discord(ticket["discord_user_id"], ticket["discord_username"])
    if not user["is_active"]:
        raise HttpError(401, "Akun sedang dinonaktifkan.")
    users.add_guild(user["id"], ticket["guild_id"], ticket["guild_name"], ticket["is_owner"])
    return users.get(user["id"])


def register_discord(ctx):
    """Username web + username Discord + OTP + password, tanpa Gmail."""
    _limit(ctx, "register")
    username, password = _username(ctx), _password(ctx)
    peek = users.peek_otp(ctx.text("discord_username", 100), ctx.text("code", 12))
    if not peek:
        raise HttpError(401, _BAD_OTP)
    existing = users.by_discord(peek["discord_user_id"])
    if existing and existing["has_password"]:
        raise ValueError("Discord ini sudah punya akun. Masuk, atau pakai Lupa password.")
    if users.taken(username, "", existing["id"] if existing else 0):
        raise ValueError("Username sudah dipakai.")
    user = _account_of(_ticket(ctx))
    if user["has_password"]:
        raise ValueError("Discord ini sudah punya akun. Masuk, atau pakai Lupa password.")
    users.set_credentials(user["id"], username, user["email"] or "", security.hash_password(password))
    return _session(user["id"], "daftar_discord")


def reset_password(ctx):
    """Lupa password (atau akun lama yang belum punya password): dibuktikan dengan OTP Discord."""
    _limit(ctx, "reset")
    password = _password(ctx)
    user = _account_of(_ticket(ctx))
    users.set_password(user["id"], security.hash_password(password))
    return _session(user["id"], "reset_password")


def bind_discord(ctx):
    """Hubungkan atau ganti Discord. Mengganti yang sudah terpasang butuh password."""
    me = ctx.user
    if me["discord_user_id"]:
        _limit(ctx, "cred")
        _check_old(ctx)
    ticket = _ticket(ctx)
    changing = bool(me["discord_user_id"]) and me["discord_user_id"] != ticket["discord_user_id"]
    if changing and me["role"] == "admin":
        raise ValueError("Discord akun admin tidak bisa diganti dari web.")
    other = users.by_discord(ticket["discord_user_id"])
    if other and other["id"] != me["id"] and (other["email"] or other["has_password"]):
        raise ValueError("Discord itu sudah terhubung ke akun lain.")
    if changing:                                  # akses server dari Discord lama ikut dicabut
        for guild in users.guilds(me["id"]):
            users.remove_guild(me["id"], guild["guild_id"])
    if other and other["id"] != me["id"]:
        users.merge(other["id"], me["id"])
    users.bind_discord(me["id"], ticket["discord_user_id"], ticket["discord_username"])
    users.add_guild(me["id"], ticket["guild_id"], ticket["guild_name"], ticket["is_owner"])
    records.audit(me["id"], "ganti_discord" if changing else "binding_discord")
    return {"user": profile_of(users.get(me["id"]))}


def _check_old(ctx):
    if ctx.user["has_password"] and not security.verify_password(
            str(ctx.data.get("password_lama") or ""), users.password_hash(ctx.user["id"])):
        raise ValueError("Password sekarang salah.")


def set_credentials(ctx):
    """Ubah username, Gmail, dan/atau password dari Profil."""
    _limit(ctx, "cred")
    username = _username(ctx)
    current = ctx.user["email"] or ""
    email = ctx.text("email", 200).lower() if "email" in ctx.data else current
    if email:
        _email(email)
    elif current or not ctx.user["discord_user_id"]:
        raise ValueError("Gmail wajib diisi.")
    password = _password(ctx) if ctx.data.get("password") or not ctx.user["has_password"] else None
    _check_old(ctx)
    if users.taken(username, email, ctx.user["id"]):
        raise ValueError("Username atau Gmail sudah dipakai.")
    users.set_credentials(ctx.user["id"], username, email, security.hash_password(password) if password else None)
    records.audit(ctx.user["id"], "ubah_kredensial")
    return {"user": profile_of(users.get(ctx.user["id"]))}


def delete_account(ctx):
    _limit(ctx, "hapus_akun")
    if ctx.user["role"] == "admin":
        raise ValueError("Akun admin tidak bisa dihapus.")
    if ctx.text("konfirmasi", 10) != "HAPUS":
        raise ValueError("Ketik HAPUS untuk konfirmasi.")
    _check_old(ctx)
    uid = ctx.user["id"]
    for row in files.of_user(uid):
        if not (row["source"] == "discord_chat" and row["guild_id"]):    # yang dikirim ke server tetap ada
            files_service.purge(row)
    records.audit(uid, "hapus_akun")
    users.erase(uid)
    return {"ok": True}


def sync_servers(ctx):
    if not ctx.user["discord_user_id"]:
        raise ValueError("Hubungkan Discord dulu.")
    if not records.allow(f"sync:{ctx.user['id']}", 3, 60):
        raise HttpError(429, "Tunggu sebentar sebelum sinkron lagi.")
    discord_guilds.sync(ctx.user)
    return {"user": profile_of(users.get(ctx.user["id"]))}


def admin_reset(ctx):
    """Admin membuat password sementara (untuk pengguna Gmail yang lupa)."""
    target = users.get(ctx.params["id"])
    if not target or target["role"] == "admin":
        not_found()
    temporary = secrets.token_urlsafe(9)
    users.set_password(target["id"], security.hash_password(temporary))
    records.audit(ctx.user["id"], "reset_password", str(target["id"]))
    return {"password": temporary, "login": target["username"] or target["email"] or target["discord_username"]}


def me(ctx):
    return {"user": profile_of(ctx.user), "now": timeutil.format_waktu(timeutil.sekarang(ctx.user["timezone"]),
                                                                       ctx.user["timezone"])}


def set_timezone(ctx):
    users.set_timezone(ctx.user["id"], ctx.text("timezone", 40))
    return {"user": profile_of(users.get(ctx.user["id"]))}


def logout(ctx):
    users.close_session(ctx.token)
    return {"ok": True}
