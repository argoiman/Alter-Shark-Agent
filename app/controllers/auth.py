import re

from app.controllers.base import HttpError
from app.models import records, users
from app.services import security, timeutil


def _limit(ctx, name):
    if not records.allow(f"{name}:{ctx.ip()}", 10, 300):
        raise HttpError(429, "Terlalu banyak percobaan. Tunggu beberapa menit.")


def _credentials(ctx):
    username = ctx.text("username", 30).lower()
    email = ctx.text("email", 200).lower()
    password = str(ctx.data.get("password") or "")
    if not re.fullmatch(r"[a-z0-9_.]{3,30}", username):
        raise ValueError("Username 3-30 karakter: huruf, angka, titik, atau garis bawah.")
    if not re.fullmatch(r"[a-z0-9._+-]+@gmail\.com", email):
        raise ValueError("Wajib memakai alamat @gmail.com.")
    if not 8 <= len(password) <= 128:
        raise ValueError("Password minimal 8 karakter.")
    return username, email, password


def profile_of(user: dict) -> dict:
    guilds = users.guilds(user["id"])
    return {"id": user["id"], "username": user["username"] or "", "email": user["email"] or "",
            "discord_username": user["discord_username"] if user["discord_user_id"] else "",
            "display_name": user["display_name"], "role": user["role"], "timezone": user["timezone"],
            "servers": guilds, "is_server_owner": any(g["is_owner"] for g in guilds)}


def _session(user, action):
    records.audit(user["id"], action)
    return {"token": users.open_session(user["id"]), "user": profile_of(user)}


def register(ctx):
    _limit(ctx, "register")
    username, email, password = _credentials(ctx)
    if users.taken(username, email):
        raise ValueError("Username atau Gmail sudah dipakai.")
    return _session(users.create(username, email, security.hash_password(password), username), "daftar")


def login(ctx):
    _limit(ctx, "login")
    row = users.by_login(ctx.text("identity", 200))
    if not row or not security.verify_password(str(ctx.data.get("password") or ""), row.get("password_hash")):
        raise HttpError(401, "Username/Gmail atau password salah.")
    if not row["is_active"]:
        raise HttpError(401, "Akun sedang dinonaktifkan.")
    return _session(users.get(row["id"]), "login")


def _ticket(ctx):
    _limit(ctx, "otp")
    ticket = users.use_otp(ctx.text("discord_username", 100), ctx.text("code", 12))
    if not ticket:
        raise HttpError(401, "Kode OTP salah atau sudah kedaluwarsa.")
    return ticket


def login_discord(ctx):
    ticket = _ticket(ctx)
    user = users.from_discord(ticket["discord_user_id"], ticket["discord_username"])
    if not user["is_active"]:
        raise HttpError(401, "Akun sedang dinonaktifkan.")
    users.add_guild(user["id"], ticket["guild_id"], ticket["guild_name"], ticket["is_owner"])
    return _session(users.get(user["id"]), "login_discord")


def bind_discord(ctx):
    ticket = _ticket(ctx)
    me = ctx.user
    other = users.by_discord(ticket["discord_user_id"])
    if other and other["id"] != me["id"]:
        if other["email"]:
            raise ValueError("Discord itu sudah terhubung ke akun Gmail lain.")
        if me["discord_user_id"]:
            raise ValueError("Akun ini sudah terhubung ke Discord lain.")
        users.merge(other["id"], me["id"])
    elif me["discord_user_id"] and me["discord_user_id"] != ticket["discord_user_id"]:
        raise ValueError("Akun ini sudah terhubung ke Discord lain.")
    users.bind_discord(me["id"], ticket["discord_user_id"], ticket["discord_username"])
    users.add_guild(me["id"], ticket["guild_id"], ticket["guild_name"], ticket["is_owner"])
    records.audit(me["id"], "binding_discord")
    return {"user": profile_of(users.get(me["id"]))}


def set_credentials(ctx):
    username, email, password = _credentials(ctx)
    if ctx.user["email"] and ctx.user["email"] != email:
        raise ValueError("Gmail yang sudah terpasang tidak bisa diganti dari sini.")
    if users.taken(username, email, ctx.user["id"]):
        raise ValueError("Username atau Gmail sudah dipakai.")
    users.set_credentials(ctx.user["id"], username, email, security.hash_password(password))
    records.audit(ctx.user["id"], "ubah_kredensial")
    return {"user": profile_of(users.get(ctx.user["id"]))}


def me(ctx):
    return {"user": profile_of(ctx.user), "now": timeutil.format_waktu(timeutil.sekarang(), ctx.user["timezone"])}


def set_timezone(ctx):
    users.set_timezone(ctx.user["id"], ctx.text("timezone", 40))
    return {"user": profile_of(users.get(ctx.user["id"]))}


def logout(ctx):
    users.close_session(ctx.token)
    return {"ok": True}
