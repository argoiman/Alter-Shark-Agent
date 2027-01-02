from app import config
from app.models import db
from app.services import security

_KOLOM = "id, username, email, discord_user_id, discord_username, display_name, role, is_active, timezone, briefing, kota"
PUBLIC = _KOLOM + ", (password_hash IS NOT NULL) AS has_password"


def get(user_id: int):
    return db.one(f"SELECT {PUBLIC} FROM users WHERE id = %s", (user_id,))


def by_discord(discord_id: str):
    return db.one(f"SELECT {PUBLIC} FROM users WHERE discord_user_id = %s", (str(discord_id),))


def candidates(identity: str) -> list:
    """Username web, Gmail, atau username Discord. Password yang menentukan akun mana."""
    identity = (identity or "").strip().lower().lstrip("@")
    if not identity:
        return []
    return db.many("SELECT * FROM users WHERE deleted_at IS NULL AND (LOWER(username) = %s OR LOWER(email) = %s "
                   "OR (discord_user_id IS NOT NULL AND LOWER(discord_username) = %s)) "
                   "ORDER BY (LOWER(username) = %s) DESC NULLS LAST, id LIMIT 3",
                   (identity, identity, identity, identity))


def taken(username: str, email: str = "", exclude_id: int = 0) -> bool:
    """Username web tidak boleh sama dengan username web atau Discord milik akun lain."""
    username = username.lower()
    return bool(db.one("SELECT 1 AS x FROM users WHERE id <> %s AND (LOWER(username) = %s "
                       "OR (discord_user_id IS NOT NULL AND LOWER(discord_username) = %s) "
                       "OR (%s <> '' AND LOWER(email) = %s))",
                       (exclude_id, username, username, email.lower(), email.lower())))


def create(username: str, email: str, password_hash: str, display_name: str):
    row = db.one("INSERT INTO users (username, email, password_hash, display_name) VALUES (%s,%s,%s,%s) RETURNING id",
                 (username, email.lower(), password_hash, display_name[:100]))
    return get(row["id"])


def password_hash(user_id: int) -> str:
    return db.one("SELECT password_hash FROM users WHERE id=%s", (user_id,))["password_hash"] or ""


def set_password(user_id: int, value: str):
    """Ganti password dan keluarkan semua sesi lama."""
    db.execute("UPDATE users SET password_hash=%s WHERE id=%s", (value, user_id))
    db.execute("DELETE FROM web_sessions WHERE user_id=%s", (user_id,))


def set_credentials(user_id: int, username: str, email: str, password_hash: str):
    db.execute("UPDATE users SET username=%s, email=%s, password_hash=COALESCE(%s, password_hash) WHERE id=%s",
               (username, email.lower() or None, password_hash, user_id))


def is_admin_identity(discord_id: str, discord_username: str) -> bool:
    """Admin hanya ditentukan lewat identitas Discord yang terverifikasi (email tidak diverifikasi)."""
    admin_id = config.env("ADMIN_DISCORD_ID")
    if admin_id:
        return str(discord_id) == admin_id
    nama = config.env("ADMIN_DISCORD_USERNAME").lower()
    return bool(nama) and (discord_username or "").lower() == nama


def admin() -> dict:
    """Akun admin sistem; dibuat bila belum ada, sekaligus mewarisi data lama tanpa pemilik."""
    row = db.one(f"SELECT {PUBLIC} FROM users WHERE role = 'admin' ORDER BY id LIMIT 1")
    if not row:
        made = db.one("INSERT INTO users (display_name, discord_user_id, discord_username, role) "
                      "VALUES ('Admin', %s, %s, 'admin') RETURNING id",
                      (config.env("ADMIN_DISCORD_ID") or None, config.env("ADMIN_DISCORD_USERNAME").lower()))
        row = get(made["id"])
    claim_orphans(row["id"])
    return row


def claim_orphans(admin_id: int):
    if db.one("SELECT 1 AS x FROM app_settings WHERE key = 'orphans_claimed'"):
        return
    for table in ("transaksi", "tugas", "arsip_file", "pengetahuan"):
        extra = " AND guild_id = ''" if table == "pengetahuan" else ""
        db.execute(f"UPDATE {table} SET user_id = %s WHERE user_id IS NULL{extra}", (admin_id,))
    db.execute("INSERT INTO app_settings (key, value) VALUES ('orphans_claimed', '1') ON CONFLICT (key) DO NOTHING")


def from_discord(discord_id: str, username: str, display_name: str = "") -> dict:
    """Ambil atau buat akun untuk identitas Discord (dikunci ke ID, bukan username)."""
    user = by_discord(discord_id)
    if not user and is_admin_identity(discord_id, username):
        boss = admin()
        if not boss["discord_user_id"]:
            db.execute("UPDATE users SET discord_user_id=%s, discord_username=%s WHERE id=%s",
                       (str(discord_id), username, boss["id"]))
            user = get(boss["id"])
    if not user:
        row = db.one("INSERT INTO users (discord_user_id, discord_username, display_name) VALUES (%s,%s,%s) "
                     "ON CONFLICT (discord_user_id) DO UPDATE SET discord_username = EXCLUDED.discord_username "
                     "RETURNING id", (str(discord_id), username, (display_name or username)[:100]))
        user = get(row["id"])
    if user["discord_username"] != username:
        db.execute("UPDATE users SET discord_username=%s WHERE id=%s", (username, user["id"]))
    if is_admin_identity(discord_id, username) and user["role"] != "admin":
        db.execute("UPDATE users SET role='admin' WHERE id=%s", (user["id"],))
    return get(user["id"])


def merge(source_id: int, target_id: int):
    """Gabungkan akun Discord-saja ke akun yang sedang login (dua-duanya sudah terbukti miliknya)."""
    if source_id == target_id:
        return
    old = get(source_id)
    for table in ("transaksi", "tugas", "arsip_file", "pengetahuan"):
        db.execute(f"UPDATE {table} SET user_id=%s WHERE user_id=%s", (target_id, source_id))
    db.execute("UPDATE profil_user SET account_id=%s WHERE account_id=%s", (target_id, source_id))
    db.execute("UPDATE riwayat_chat SET channel_key=%s WHERE channel_key=%s",
               (f"user:{target_id}", f"user:{source_id}"))
    db.execute("UPDATE chat_rooms SET user_id=%s WHERE user_id=%s AND NOT is_default", (target_id, source_id))
    db.execute("INSERT INTO user_sheets (user_id, sheet_id, url, name, structure) "
               "SELECT %s, sheet_id, url, name, structure FROM user_sheets WHERE user_id=%s "
               "ON CONFLICT (user_id, sheet_id) DO NOTHING", (target_id, source_id))
    db.execute("INSERT INTO user_discord_guilds (user_id, guild_id, guild_name, is_owner) "
               "SELECT %s, guild_id, guild_name, is_owner FROM user_discord_guilds WHERE user_id=%s "
               "ON CONFLICT (user_id, guild_id) DO NOTHING", (target_id, source_id))
    for table in ("pengingat", "jadwal", "utang", "notifikasi"):
        db.execute(f"UPDATE {table} SET user_id=%s WHERE user_id=%s", (target_id, source_id))
    db.execute("INSERT INTO anggaran (user_id, kategori, batas, peringatan) SELECT %s, kategori, batas, peringatan "
               "FROM anggaran WHERE user_id=%s ON CONFLICT (user_id, kategori) DO NOTHING", (target_id, source_id))
    db.execute("DELETE FROM users WHERE id=%s", (source_id,))
    if old and old["role"] == "admin":
        db.execute("UPDATE users SET role='admin' WHERE id=%s", (target_id,))


def bind_discord(user_id: int, discord_id: str, username: str):
    db.execute("UPDATE users SET discord_user_id=%s, discord_username=%s WHERE id=%s",
               (str(discord_id), username, user_id))
    if is_admin_identity(discord_id, username):
        db.execute("UPDATE users SET role='admin' WHERE id=%s", (user_id,))


# ---- server Discord ----
def add_guild(user_id: int, guild_id: str, guild_name: str = "", is_owner=None):
    if not guild_id:
        return
    db.execute("INSERT INTO user_discord_guilds (user_id, guild_id, guild_name, is_owner) VALUES (%s,%s,%s,%s) "
               "ON CONFLICT (user_id, guild_id) DO UPDATE SET "
               "guild_name = COALESCE(NULLIF(EXCLUDED.guild_name,''), user_discord_guilds.guild_name), "
               "is_owner = CASE WHEN %s THEN EXCLUDED.is_owner ELSE user_discord_guilds.is_owner END",
               (user_id, str(guild_id), guild_name[:150], bool(is_owner), is_owner is not None))


def guilds(user_id: int) -> list:
    return db.many("SELECT guild_id, guild_name, is_owner FROM user_discord_guilds WHERE user_id=%s ORDER BY id",
                   (user_id,))


# ---- sesi web ----
def open_session(user_id: int) -> str:
    token = security.new_token()
    db.execute("INSERT INTO web_sessions (token, user_id, expires_at) "
               "VALUES (%s, %s, now() + make_interval(days => %s))",
               (security.token_hash(token), user_id, config.SESSION_DAYS))
    return token


def by_session(token: str):
    cols = ", ".join("u." + c for c in _KOLOM.split(", ")) + ", (u.password_hash IS NOT NULL) AS has_password"
    return db.one(f"SELECT {cols} FROM web_sessions s JOIN users u ON u.id = s.user_id "
                  "WHERE s.token = %s AND s.expires_at > now() AND u.is_active",
                  (security.token_hash(token),))


def close_session(token: str):
    db.execute("DELETE FROM web_sessions WHERE token = %s", (security.token_hash(token),))


# ---- OTP ----
def create_otp(discord_id: str, username: str, guild_id: str, guild_name: str, is_owner: bool) -> str:
    db.execute("UPDATE discord_otp_tickets SET used=TRUE WHERE discord_user_id=%s", (str(discord_id),))
    code = security.otp_code()
    db.execute("INSERT INTO discord_otp_tickets (code, discord_user_id, discord_username, guild_id, guild_name, "
               "is_owner, expires_at) VALUES (%s,%s,%s,%s,%s,%s, (now() AT TIME ZONE 'UTC') + interval '5 minutes')",
               (code, str(discord_id), username, str(guild_id), guild_name[:150], is_owner))
    return code


def peek_otp(username: str, code: str):
    """Lihat tiket tanpa memakainya, supaya salah isi form tidak menghanguskan kode."""
    return db.one("SELECT * FROM discord_otp_tickets WHERE code=%s AND LOWER(discord_username)=%s AND used=FALSE "
                  "AND expires_at > (now() AT TIME ZONE 'UTC')",
                  ((code or "").strip().upper(), (username or "").strip().lower().lstrip("@")))


def use_otp(username: str, code: str):
    return db.one("UPDATE discord_otp_tickets SET used=TRUE WHERE code=%s AND LOWER(discord_username)=%s "
                  "AND used=FALSE AND expires_at > (now() AT TIME ZONE 'UTC') RETURNING *",
                  ((code or "").strip().upper(), (username or "").strip().lower().lstrip("@")))


# ---- kelola user (admin) ----
def listing() -> list:
    return db.many(f"SELECT {PUBLIC} FROM users WHERE deleted_at IS NULL ORDER BY id")


def toggle_active(user_id: int):
    db.execute("UPDATE users SET is_active = NOT is_active WHERE id=%s AND role <> 'admin'", (user_id,))
    db.execute("DELETE FROM web_sessions WHERE user_id IN (SELECT id FROM users WHERE id=%s AND NOT is_active)",
               (user_id,))


def set_timezone(user_id: int, tz: str):
    if tz in config.TIMEZONES:
        db.execute("UPDATE users SET timezone=%s WHERE id=%s", (tz, user_id))


# ---- server & hapus akun ----
def with_discord() -> list:
    return db.many(f"SELECT {PUBLIC} FROM users WHERE discord_user_id IS NOT NULL AND is_active ORDER BY id")


def remove_guild(user_id: int, guild_id: str):
    db.execute("DELETE FROM user_discord_guilds WHERE user_id=%s AND guild_id=%s", (user_id, str(guild_id)))


def erase(user_id: int):
    """Hapus data pribadi. Baris akun tersisa hanya sebagai nama pengirim di konteks server."""
    keys = [f"user:{user_id}"] + [f"room:{r['id']}" for r in
                                   db.many("SELECT id FROM chat_rooms WHERE user_id=%s", (user_id,))]
    db.execute("DELETE FROM riwayat_chat WHERE channel_key = ANY(%s)", (keys,))
    db.execute("DELETE FROM chat_summaries WHERE channel_key = ANY(%s)", (keys,))
    for sql in ("DELETE FROM chat_rooms WHERE user_id=%s", "DELETE FROM transaksi WHERE user_id=%s",
                "DELETE FROM tugas WHERE user_id=%s", "DELETE FROM pengetahuan WHERE user_id=%s AND guild_id=''",
                "DELETE FROM profil_user WHERE account_id=%s", "DELETE FROM user_sheets WHERE user_id=%s",
                "DELETE FROM user_discord_guilds WHERE user_id=%s", "DELETE FROM web_sessions WHERE user_id=%s",
                "DELETE FROM pengingat WHERE user_id=%s", "DELETE FROM jadwal WHERE user_id=%s",
                "DELETE FROM anggaran WHERE user_id=%s", "DELETE FROM utang WHERE user_id=%s",
                "DELETE FROM notifikasi WHERE user_id=%s", "DELETE FROM pemakaian WHERE user_id=%s"):
        db.execute(sql, (user_id,))
    db.execute("UPDATE users SET username=NULL, email=NULL, password_hash=NULL, discord_user_id=NULL, "
               "discord_username='', briefing=FALSE, kota='', is_active=FALSE, deleted_at=now() WHERE id=%s AND role <> 'admin'", (user_id,))


# ---- preferensi ringkasan pagi & batas pakai ----
def set_briefing(user_id: int, active: bool, city=None):
    db.execute("UPDATE users SET briefing=%s, kota=COALESCE(%s, kota) WHERE id=%s",
               (bool(active), None if city is None else str(city).strip()[:60], user_id))


def subscribers() -> list:
    return db.many(f"SELECT {PUBLIC} FROM users WHERE briefing AND is_active AND deleted_at IS NULL ORDER BY id")


def set_limit(user_id: int, value):
    db.execute("UPDATE users SET batas_harian=%s WHERE id=%s", (value, user_id))
