import os
import secrets
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")


def get_connection():
    return psycopg2.connect(DATABASE_URL)


def init_db():
    """Memastikan seluruh tabel Fase 1-4 tersedia di Neon & memigrasi data lama ke akun Owner."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.web_sessions') IS NOT NULL AS ada;")
            row = cur.fetchone()
            if (row["ada"] if isinstance(row, dict) else row[0]):
                return
    queries = [
        """
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email VARCHAR(255) UNIQUE,
            password_hash TEXT,
            discord_user_id VARCHAR(64) UNIQUE,
            discord_username VARCHAR(100) DEFAULT '',
            display_name VARCHAR(100) NOT NULL,
            role VARCHAR(20) NOT NULL DEFAULT 'member',
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS user_discord_guilds (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            guild_id VARCHAR(64) NOT NULL,
            guild_name VARCHAR(150) DEFAULT '',
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, guild_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS discord_otp_tickets (
            id SERIAL PRIMARY KEY,
            code VARCHAR(16) UNIQUE NOT NULL,
            discord_user_id VARCHAR(64) NOT NULL,
            discord_username VARCHAR(100) DEFAULT '',
            guild_id VARCHAR(64) DEFAULT '',
            guild_name VARCHAR(150) DEFAULT '',
            used BOOLEAN DEFAULT FALSE,
            expires_at TIMESTAMP NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS web_sessions (
            id SERIAL PRIMARY KEY,
            token VARCHAR(128) UNIQUE NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TIMESTAMP NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS transaksi (
            id SERIAL PRIMARY KEY,
            user_id INTEGER,
            keterangan TEXT NOT NULL,
            nominal INTEGER NOT NULL,
            kategori VARCHAR(50) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        ALTER TABLE transaksi ADD COLUMN IF NOT EXISTS user_id INTEGER;
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_transaksi_user_id ON transaksi (user_id, id DESC);
        """,
        """
        CREATE TABLE IF NOT EXISTS tugas (
            id SERIAL PRIMARY KEY,
            user_id INTEGER,
            judul TEXT NOT NULL,
            deskripsi TEXT DEFAULT '',
            deadline VARCHAR(100) DEFAULT 'Belum ditentukan',
            status VARCHAR(20) DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        ALTER TABLE tugas ADD COLUMN IF NOT EXISTS user_id INTEGER;
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_tugas_user_id ON tugas (user_id, id DESC);
        """,
        """
        CREATE TABLE IF NOT EXISTS memori (
            id SERIAL PRIMARY KEY,
            kategori VARCHAR(50) NOT NULL,
            isi TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS arsip_file (
            id SERIAL PRIMARY KEY,
            nama_file TEXT NOT NULL,
            tipe_file VARCHAR(30) NOT NULL,
            ukuran_kb INTEGER DEFAULT 0,
            telegram_file_id TEXT NOT NULL,
            vault_message_id INTEGER DEFAULT 0,
            keterangan TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS pengetahuan (
            id SERIAL PRIMARY KEY,
            topik VARCHAR(150) NOT NULL,
            sumber VARCHAR(150) DEFAULT 'Catatan Pribadi',
            isi TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS riwayat_chat (
            id SERIAL PRIMARY KEY,
            channel_key VARCHAR(120) NOT NULL,
            user_id VARCHAR(64) DEFAULT '',
            username VARCHAR(100) DEFAULT 'User',
            role VARCHAR(20) NOT NULL,
            pesan TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_riwayat_chat_channel ON riwayat_chat (channel_key, id DESC);
        """,
        """
        CREATE TABLE IF NOT EXISTS profil_user (
            id SERIAL PRIMARY KEY,
            platform VARCHAR(20) NOT NULL,
            user_id VARCHAR(64) NOT NULL,
            username VARCHAR(100) DEFAULT '',
            kategori VARCHAR(50) DEFAULT 'Umum',
            fakta TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_profil_user_lookup ON profil_user (platform, user_id);
        """,
    ]
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            for q in queries:
                cur.execute(q)

            # Pastikan akun Owner utama tersedia & mewarisi seluruh data lama (user_id IS NULL)
            owner_dc_id = os.getenv("DISCORD_OWNER_ID", "").strip() or None
            owner_dc_user = os.getenv("OWNER_DISCORD_USERNAME", "xunozu").strip().lower()
            owner_email = os.getenv("OWNER_EMAIL", "").strip().lower() or None

            cur.execute("SELECT * FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1;")
            owner_row = cur.fetchone()

            if not owner_row and owner_dc_id:
                cur.execute("SELECT * FROM users WHERE discord_user_id = %s LIMIT 1;", (owner_dc_id,))
                owner_row = cur.fetchone()

            if not owner_row and owner_dc_user:
                cur.execute("SELECT * FROM users WHERE LOWER(discord_username) = %s LIMIT 1;", (owner_dc_user,))
                owner_row = cur.fetchone()

            if not owner_row and owner_email:
                cur.execute("SELECT * FROM users WHERE LOWER(email) = %s LIMIT 1;", (owner_email,))
                owner_row = cur.fetchone()

            if not owner_row:
                cur.execute(
                    """
                    INSERT INTO users (email, discord_user_id, discord_username, display_name, role)
                    VALUES (%s, %s, %s, %s, 'owner')
                    RETURNING *;
                    """,
                    (owner_email, owner_dc_id, owner_dc_user or "xunozu", "Argo (Owner)"),
                )
                owner_row = cur.fetchone()
            else:
                cur.execute(
                    """
                    UPDATE users
                    SET role = 'owner',
                        discord_user_id = COALESCE(discord_user_id, %s),
                        discord_username = CASE WHEN discord_username = '' THEN %s ELSE discord_username END,
                        email = COALESCE(email, %s)
                    WHERE id = %s;
                    """,
                    (owner_dc_id, owner_dc_user or "xunozu", owner_email, owner_row["id"]),
                )

            owner_id = owner_row["id"]
            cur.execute("UPDATE transaksi SET user_id = %s WHERE user_id IS NULL;", (owner_id,))
            cur.execute("UPDATE tugas SET user_id = %s WHERE user_id IS NULL;", (owner_id,))
        conn.commit()


def ambil_owner_user_id() -> int:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1;")
            row = cur.fetchone()
            if row:
                return int(row["id"])
    init_db()
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1;")
            row = cur.fetchone()
            return int(row["id"]) if row else 1


# ================= MODUL USER, OTP DISCORD & SESSION (FASE 4) =================

def _cek_apakah_owner(email: str = "", discord_user_id: str = "", discord_username: str = "") -> bool:
    owner_dc_id = os.getenv("DISCORD_OWNER_ID", "").strip()
    owner_dc_user = os.getenv("OWNER_DISCORD_USERNAME", "xunozu").strip().lower()
    owner_email = os.getenv("OWNER_EMAIL", "").strip().lower()

    if owner_dc_id and discord_user_id and str(discord_user_id).strip() == owner_dc_id:
        return True
    if owner_dc_user and discord_username and discord_username.strip().lower() == owner_dc_user:
        return True
    if owner_email and email and email.strip().lower() == owner_email:
        return True
    return False


def ambil_user_by_id(user_id: int) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, email, discord_user_id, discord_username, display_name, role, is_active,
                       TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI') AS created_at
                FROM users
                WHERE id = %s;
                """,
                (user_id,),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def ambil_user_by_email(email: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE LOWER(email) = %s LIMIT 1;", (email.strip().lower(),))
            row = cur.fetchone()
    return dict(row) if row else None


def ambil_user_by_discord_id(discord_user_id: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE discord_user_id = %s LIMIT 1;", (str(discord_user_id).strip(),))
            row = cur.fetchone()
    return dict(row) if row else None


def buat_user_email(email: str, password_hash: str, display_name: str) -> dict:
    email_clean = email.strip().lower()
    is_owner = _cek_apakah_owner(email=email_clean)

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if is_owner:
                cur.execute("SELECT * FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1;")
                existing_owner = cur.fetchone()
                if existing_owner and not existing_owner.get("email"):
                    cur.execute(
                        """
                        UPDATE users
                        SET email = %s, password_hash = %s, display_name = %s
                        WHERE id = %s
                        RETURNING id, email, discord_user_id, discord_username, display_name, role;
                        """,
                        (email_clean, password_hash, display_name.strip(), existing_owner["id"]),
                    )
                    row = cur.fetchone()
                    conn.commit()
                    return dict(row)

            role = "owner" if is_owner else "member"
            cur.execute(
                """
                INSERT INTO users (email, password_hash, display_name, role)
                VALUES (%s, %s, %s, %s)
                RETURNING id, email, discord_user_id, discord_username, display_name, role;
                """,
                (email_clean, password_hash, display_name.strip(), role),
            )
            row = cur.fetchone()
        conn.commit()
    return dict(row)


def buat_tiket_otp_discord(
    discord_user_id: str,
    discord_username: str,
    guild_id: str = "",
    guild_name: str = "",
    ttl_menit: int = 10,
) -> dict:
    """Membuat tiket OTP ephemeral 6 karakter untuk login / binding akun web."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(6))
    expires_at = datetime.utcnow() + timedelta(minutes=ttl_menit)

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE discord_otp_tickets
                SET used = TRUE
                WHERE discord_user_id = %s AND used = FALSE;
                """,
                (str(discord_user_id),),
            )
            cur.execute(
                """
                INSERT INTO discord_otp_tickets (code, discord_user_id, discord_username, guild_id, guild_name, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id, code, discord_user_id, discord_username, guild_id, guild_name, expires_at;
                """,
                (code, str(discord_user_id), discord_username[:100], str(guild_id), guild_name[:150], expires_at),
            )
            row = cur.fetchone()
        conn.commit()
    return dict(row)


def verifikasi_dan_pakai_otp_discord(code: str) -> dict | None:
    """Memvalidasi kode OTP Discord dan menandainya sudah terpakai."""
    kode_bersih = (code or "").strip().upper()
    if not kode_bersih:
        return None

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT *
                FROM discord_otp_tickets
                WHERE code = %s AND used = FALSE AND expires_at > NOW()
                LIMIT 1;
                """,
                (kode_bersih,),
            )
            ticket = cur.fetchone()
            if not ticket:
                return None

            cur.execute("UPDATE discord_otp_tickets SET used = TRUE WHERE id = %s;", (ticket["id"],))
        conn.commit()
    return dict(ticket)


def catat_guild_user(user_id: int, guild_id: str, guild_name: str = ""):
    if not guild_id:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_discord_guilds (user_id, guild_id, guild_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (user_id, guild_id)
                DO UPDATE SET guild_name = CASE
                    WHEN EXCLUDED.guild_name <> '' THEN EXCLUDED.guild_name
                    ELSE user_discord_guilds.guild_name
                END;
                """,
                (user_id, str(guild_id), guild_name[:150]),
            )
        conn.commit()


def ambil_guild_user(user_id: int) -> list:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT guild_id, guild_name, TO_CHAR(joined_at, 'YYYY-MM-DD HH24:MI') AS joined_at
                FROM user_discord_guilds
                WHERE user_id = %s
                ORDER BY id ASC;
                """,
                (user_id,),
            )
            return [dict(r) for r in cur.fetchall()]


def login_atau_daftar_via_discord_ticket(ticket: dict, display_name_opsional: str = "") -> dict:
    """Login atau membuat akun baru dari tiket OTP Discord yang valid."""
    dc_id = str(ticket["discord_user_id"]).strip()
    dc_user = (ticket.get("discord_username") or "DiscordUser").strip()
    guild_id = str(ticket.get("guild_id") or "").strip()
    guild_name = (ticket.get("guild_name") or "").strip()

    is_owner = _cek_apakah_owner(discord_user_id=dc_id, discord_username=dc_user)

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE discord_user_id = %s LIMIT 1;", (dc_id,))
            user = cur.fetchone()

            if not user and is_owner:
                cur.execute(
                    """
                    SELECT * FROM users
                    WHERE role = 'owner' OR LOWER(discord_username) = %s
                    ORDER BY id ASC LIMIT 1;
                    """,
                    (dc_user.lower(),),
                )
                user = cur.fetchone()

            if user:
                new_role = "owner" if (is_owner or user["role"] == "owner") else user["role"]
                cur.execute(
                    """
                    UPDATE users
                    SET discord_user_id = %s,
                        discord_username = %s,
                        role = %s
                    WHERE id = %s
                    RETURNING id, email, discord_user_id, discord_username, display_name, role;
                    """,
                    (dc_id, dc_user, new_role, user["id"]),
                )
                user_final = dict(cur.fetchone())
            else:
                nama = (display_name_opsional or dc_user or "Member Alter Shark").strip()
                role = "owner" if is_owner else "member"
                cur.execute(
                    """
                    INSERT INTO users (discord_user_id, discord_username, display_name, role)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, email, discord_user_id, discord_username, display_name, role;
                    """,
                    (dc_id, dc_user, nama, role),
                )
                user_final = dict(cur.fetchone())

            if user_final["role"] == "owner":
                cur.execute("UPDATE transaksi SET user_id = %s WHERE user_id IS NULL;", (user_final["id"],))
                cur.execute("UPDATE tugas SET user_id = %s WHERE user_id IS NULL;", (user_final["id"],))

        conn.commit()

    if guild_id:
        catat_guild_user(user_final["id"], guild_id, guild_name)

    return user_final


def bind_discord_ke_user(user_id: int, ticket: dict) -> dict:
    """Menautkan akun Discord ke user yang sudah login (dan me-merge jika akun Discord terpisah sudah ada)."""
    dc_id = str(ticket["discord_user_id"]).strip()
    dc_user = (ticket.get("discord_username") or "").strip()
    guild_id = str(ticket.get("guild_id") or "").strip()
    guild_name = (ticket.get("guild_name") or "").strip()
    is_owner = _cek_apakah_owner(discord_user_id=dc_id, discord_username=dc_user)

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE id = %s FOR UPDATE;", (user_id,))
            target_user = cur.fetchone()
            if not target_user:
                raise ValueError("Akun utama tidak ditemukan.")

            cur.execute("SELECT * FROM users WHERE discord_user_id = %s AND id <> %s FOR UPDATE;", (dc_id, user_id))
            dup_user = cur.fetchone()

            merged_role = target_user["role"]
            if is_owner or (dup_user and dup_user["role"] == "owner"):
                merged_role = "owner"

            if dup_user:
                dup_id = dup_user["id"]
                cur.execute("UPDATE transaksi SET user_id = %s WHERE user_id = %s;", (user_id, dup_id))
                cur.execute("UPDATE tugas SET user_id = %s WHERE user_id = %s;", (user_id, dup_id))
                cur.execute(
                    """
                    INSERT INTO user_discord_guilds (user_id, guild_id, guild_name)
                    SELECT %s, guild_id, guild_name FROM user_discord_guilds WHERE user_id = %s
                    ON CONFLICT (user_id, guild_id) DO NOTHING;
                    """,
                    (user_id, dup_id),
                )
                cur.execute("DELETE FROM users WHERE id = %s;", (dup_id,))

            cur.execute(
                """
                UPDATE users
                SET discord_user_id = %s,
                    discord_username = %s,
                    role = %s
                WHERE id = %s
                RETURNING id, email, discord_user_id, discord_username, display_name, role;
                """,
                (dc_id, dc_user, merged_role, user_id),
            )
            updated = dict(cur.fetchone())

            if updated["role"] == "owner":
                cur.execute("UPDATE transaksi SET user_id = %s WHERE user_id IS NULL;", (user_id,))
                cur.execute("UPDATE tugas SET user_id = %s WHERE user_id IS NULL;", (user_id,))

        conn.commit()

    if guild_id:
        catat_guild_user(user_id, guild_id, guild_name)

    return updated


def bind_email_ke_user(user_id: int, email: str, password_hash: str) -> dict:
    """Menautkan Gmail & Password ke akun user yang login via Discord OTP (plus merge jika email sudah terdaftar)."""
    email_clean = email.strip().lower()
    is_owner = _cek_apakah_owner(email=email_clean)

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE id = %s FOR UPDATE;", (user_id,))
            target_user = cur.fetchone()
            if not target_user:
                raise ValueError("Akun utama tidak ditemukan.")

            cur.execute("SELECT * FROM users WHERE LOWER(email) = %s AND id <> %s FOR UPDATE;", (email_clean, user_id))
            dup_user = cur.fetchone()

            merged_role = target_user["role"]
            if is_owner or (dup_user and dup_user["role"] == "owner"):
                merged_role = "owner"

            if dup_user:
                dup_id = dup_user["id"]
                cur.execute("UPDATE transaksi SET user_id = %s WHERE user_id = %s;", (user_id, dup_id))
                cur.execute("UPDATE tugas SET user_id = %s WHERE user_id = %s;", (user_id, dup_id))
                cur.execute(
                    """
                    INSERT INTO user_discord_guilds (user_id, guild_id, guild_name)
                    SELECT %s, guild_id, guild_name FROM user_discord_guilds WHERE user_id = %s
                    ON CONFLICT (user_id, guild_id) DO NOTHING;
                    """,
                    (user_id, dup_id),
                )
                cur.execute("DELETE FROM users WHERE id = %s;", (dup_id,))

            cur.execute(
                """
                UPDATE users
                SET email = %s,
                    password_hash = %s,
                    role = %s
                WHERE id = %s
                RETURNING id, email, discord_user_id, discord_username, display_name, role;
                """,
                (email_clean, password_hash, merged_role, user_id),
            )
            updated = dict(cur.fetchone())
        conn.commit()
    return updated


def buat_web_session(user_id: int, hari_berlaku: int = 14) -> str:
    token = secrets.token_urlsafe(48)
    expires_at = datetime.utcnow() + timedelta(days=hari_berlaku)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO web_sessions (token, user_id, expires_at)
                VALUES (%s, %s, %s);
                """,
                (token, user_id, expires_at),
            )
        conn.commit()
    return token


def ambil_user_dari_session(token: str) -> dict | None:
    if not token:
        return None
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT u.id, u.email, u.discord_user_id, u.discord_username, u.display_name, u.role, u.is_active
                FROM web_sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = %s AND s.expires_at > NOW() AND u.is_active = TRUE
                LIMIT 1;
                """,
                (token.strip(),),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def hapus_web_session(token: str):
    if not token:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM web_sessions WHERE token = %s;", (token.strip(),))
        conn.commit()


# ================= MODUL TRANSAKSI (FASE 1 + ISOLASI USER FASE 4) =================

def tambah_transaksi(keterangan: str, nominal: int, kategori: str, user_id: int | None = None) -> dict:
    uid = user_id if user_id is not None else ambil_owner_user_id()
    query = """
    INSERT INTO transaksi (user_id, keterangan, nominal, kategori)
    VALUES (%s, %s, %s, %s)
    RETURNING id, user_id, keterangan, nominal, kategori, created_at;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (uid, keterangan, nominal, kategori))
            row = cur.fetchone()
        conn.commit()
    return {
        "status": "berhasil",
        "id": row["id"],
        "keterangan": row["keterangan"],
        "nominal": row["nominal"],
        "kategori": row["kategori"],
    }


def cek_ringkasan_keuangan(user_id: int | None = None) -> dict:
    uid = user_id if user_id is not None else ambil_owner_user_id()
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT COALESCE(SUM(nominal), 0) AS total FROM transaksi WHERE user_id = %s;", (uid,))
            total = cur.fetchone()["total"]

            cur.execute(
                """
                SELECT keterangan, nominal, kategori, TO_CHAR(created_at, 'DD Mon HH24:MI') AS waktu
                FROM transaksi
                WHERE user_id = %s
                ORDER BY id DESC
                LIMIT 5;
                """,
                (uid,),
            )
            terbaru = [dict(r) for r in cur.fetchall()]

    return {
        "total_pengeluaran": int(total),
        "transaksi_terakhir": terbaru,
    }


def ambil_semua_transaksi(user_id: int | None = None) -> list:
    uid = user_id if user_id is not None else ambil_owner_user_id()
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, keterangan, nominal, kategori, TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI') AS waktu
                FROM transaksi
                WHERE user_id = %s
                ORDER BY id DESC
                LIMIT 100;
                """,
                (uid,),
            )
            return [dict(r) for r in cur.fetchall()]


def hapus_transaksi(transaksi_id: int, user_id: int | None = None) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            if user_id is not None:
                cur.execute(
                    "DELETE FROM transaksi WHERE id = %s AND user_id = %s RETURNING id;",
                    (transaksi_id, user_id),
                )
            else:
                cur.execute("DELETE FROM transaksi WHERE id = %s RETURNING id;", (transaksi_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Transaksi ID {transaksi_id} tidak ditemukan."}
    return {"status": "terhapus", "id": transaksi_id}


# ================= MODUL TUGAS & JADWAL (FASE 2 + ISOLASI USER FASE 4) =================

def tambah_tugas(judul: str, deadline: str = "Belum ditentukan", deskripsi: str = "", user_id: int | None = None) -> dict:
    uid = user_id if user_id is not None else ambil_owner_user_id()
    query = """
    INSERT INTO tugas (user_id, judul, deskripsi, deadline, status)
    VALUES (%s, %s, %s, %s, 'pending')
    RETURNING id, judul, deskripsi, deadline, status;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (uid, judul, deskripsi, deadline))
            row = cur.fetchone()
        conn.commit()
    return {"status": "berhasil", "tugas": dict(row)}


def daftar_tugas(status: str = "pending", user_id: int | None = None) -> dict:
    uid = user_id if user_id is not None else ambil_owner_user_id()
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if status == "semua":
                cur.execute(
                    """
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    WHERE user_id = %s
                    ORDER BY id DESC
                    LIMIT 50;
                    """,
                    (uid,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    WHERE user_id = %s AND status = %s
                    ORDER BY id ASC
                    LIMIT 50;
                    """,
                    (uid, status),
                )
            rows = [dict(r) for r in cur.fetchall()]
    return {"filter_status": status, "jumlah": len(rows), "daftar_tugas": rows}


def selesaikan_tugas(tugas_id: int, user_id: int | None = None) -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if user_id is not None:
                cur.execute(
                    """
                    UPDATE tugas
                    SET status = 'selesai'
                    WHERE id = %s AND user_id = %s
                    RETURNING id, judul, status;
                    """,
                    (tugas_id, user_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE tugas
                    SET status = 'selesai'
                    WHERE id = %s
                    RETURNING id, judul, status;
                    """,
                    (tugas_id,),
                )
            row = cur.fetchone()
        conn.commit()
    if not row:
        return {"status": "gagal", "pesan": f"Tugas dengan ID {tugas_id} tidak ditemukan."}
    return {"status": "berhasil", "tugas": dict(row)}


def hapus_tugas(tugas_id: int, user_id: int | None = None) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            if user_id is not None:
                cur.execute("DELETE FROM tugas WHERE id = %s AND user_id = %s RETURNING id;", (tugas_id, user_id))
            else:
                cur.execute("DELETE FROM tugas WHERE id = %s RETURNING id;", (tugas_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Tugas ID {tugas_id} tidak ditemukan."}
    return {"status": "terhapus", "id": tugas_id}


def ambil_semua_tugas(user_id: int | None = None) -> list:
    return daftar_tugas("semua", user_id=user_id)["daftar_tugas"]


# ================= MODUL LONG-TERM MEMORY OWNER (FASE 2) =================

def simpan_memori(kategori: str, isi: str) -> dict:
    query = """
    INSERT INTO memori (kategori, isi)
    VALUES (%s, %s)
    RETURNING id, kategori, isi;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (kategori, isi))
            row = cur.fetchone()
        conn.commit()
    return {"status": "tersimpan", "memori": dict(row)}


def ambil_semua_memori() -> list:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, kategori, isi, TO_CHAR(created_at, 'YYYY-MM-DD') AS tanggal
                FROM memori
                ORDER BY id ASC
                LIMIT 100;
                """
            )
            return [dict(r) for r in cur.fetchall()]


def hapus_memori(memori_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM memori WHERE id = %s RETURNING id;", (memori_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Memori ID {memori_id} tidak ditemukan."}
    return {"status": "terhapus", "id": memori_id}


# ================= MODUL ARSIP FILE TELEGRAM VAULT (FASE 2.5) =================

def simpan_arsip_file(
    nama_file: str,
    tipe_file: str,
    ukuran_kb: int,
    telegram_file_id: str,
    vault_message_id: int = 0,
    keterangan: str = "",
) -> dict:
    query = """
    INSERT INTO arsip_file (nama_file, tipe_file, ukuran_kb, telegram_file_id, vault_message_id, keterangan)
    VALUES (%s, %s, %s, %s, %s, %s)
    RETURNING id, nama_file, tipe_file, ukuran_kb, vault_message_id, keterangan;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                query,
                (nama_file, tipe_file, ukuran_kb, telegram_file_id, vault_message_id, keterangan),
            )
            row = cur.fetchone()
        conn.commit()
    return {"status": "tersimpan", "arsip": dict(row)}


def cari_arsip_file(kata_kunci: str = "") -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if kata_kunci.strip():
                pola = f"%{kata_kunci.strip()}%"
                cur.execute(
                    """
                    SELECT id, nama_file, tipe_file, ukuran_kb, vault_message_id, keterangan,
                           TO_CHAR(created_at, 'DD Mon YYYY HH24:MI') AS waktu
                    FROM arsip_file
                    WHERE nama_file ILIKE %s OR keterangan ILIKE %s
                    ORDER BY id DESC
                    LIMIT 50;
                    """,
                    (pola, pola),
                )
            else:
                cur.execute(
                    """
                    SELECT id, nama_file, tipe_file, ukuran_kb, vault_message_id, keterangan,
                           TO_CHAR(created_at, 'DD Mon YYYY HH24:MI') AS waktu
                    FROM arsip_file
                    ORDER BY id DESC
                    LIMIT 50;
                    """
                )
            rows = [dict(r) for r in cur.fetchall()]
    return {"jumlah": len(rows), "daftar_file": rows}


def ambil_arsip_by_id(arsip_id: int) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, nama_file, tipe_file, ukuran_kb, telegram_file_id, vault_message_id, keterangan
                FROM arsip_file
                WHERE id = %s;
                """,
                (arsip_id,),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def hapus_arsip_file(arsip_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM arsip_file WHERE id = %s RETURNING id;", (arsip_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Arsip ID {arsip_id} tidak ditemukan."}
    return {"status": "terhapus", "id": arsip_id}


def ambil_semua_arsip() -> list:
    return cari_arsip_file("")["daftar_file"]


# ================= MODUL KNOWLEDGE BASE (FASE 3) =================

def simpan_pengetahuan(topik: str, isi: str, sumber: str = "Catatan User") -> dict:
    query = """
    INSERT INTO pengetahuan (topik, sumber, isi)
    VALUES (%s, %s, %s)
    RETURNING id, topik, sumber;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (topik, sumber, isi[:12000]))
            row = cur.fetchone()
        conn.commit()
    return {"status": "tersimpan", "pengetahuan": dict(row)}


def cari_pengetahuan(kata_kunci: str = "") -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if kata_kunci.strip():
                pola = f"%{kata_kunci.strip()}%"
                cur.execute(
                    """
                    SELECT id, topik, sumber, isi, TO_CHAR(created_at, 'DD Mon YYYY') AS tanggal
                    FROM pengetahuan
                    WHERE topik ILIKE %s OR isi ILIKE %s OR sumber ILIKE %s
                    ORDER BY id DESC
                    LIMIT 10;
                    """,
                    (pola, pola, pola),
                )
            else:
                cur.execute(
                    """
                    SELECT id, topik, sumber, LEFT(isi, 500) AS ringkasan, TO_CHAR(created_at, 'DD Mon YYYY') AS tanggal
                    FROM pengetahuan
                    ORDER BY id DESC
                    LIMIT 30;
                    """
                )
            rows = [dict(r) for r in cur.fetchall()]
    return {"jumlah": len(rows), "hasil_materi": rows}


def ambil_detail_pengetahuan(pengetahuan_id: int) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, topik, sumber, isi, TO_CHAR(created_at, 'DD Mon YYYY HH24:MI') AS tanggal
                FROM pengetahuan
                WHERE id = %s;
                """,
                (pengetahuan_id,),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def hapus_pengetahuan(pengetahuan_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM pengetahuan WHERE id = %s RETURNING id;", (pengetahuan_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Materi ID {pengetahuan_id} tidak ditemukan."}
    return {"status": "terhapus", "id": pengetahuan_id}


def ambil_semua_pengetahuan() -> list:
    return cari_pengetahuan("")["hasil_materi"]


# ================= MODUL KONTEKS CHAT & PERSONALISASI PER USER =================

def simpan_riwayat_chat(channel_key: str, role: str, pesan: str, user_id: str = "", username: str = "User"):
    if not channel_key or not pesan.strip():
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO riwayat_chat (channel_key, user_id, username, role, pesan)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (channel_key, str(user_id), username[:100], role, pesan[:4000]),
            )
            cur.execute(
                """
                DELETE FROM riwayat_chat
                WHERE channel_key = %s
                  AND id NOT IN (
                      SELECT id FROM riwayat_chat
                      WHERE channel_key = %s
                      ORDER BY id DESC
                      LIMIT 30
                  );
                """,
                (channel_key, channel_key),
            )
        conn.commit()


def ambil_riwayat_chat(channel_key: str, limit: int = 12) -> list:
    if not channel_key:
        return []
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT user_id, username, role, pesan
                FROM riwayat_chat
                WHERE channel_key = %s
                ORDER BY id DESC
                LIMIT %s;
                """,
                (channel_key, limit),
            )
            rows = [dict(r) for r in cur.fetchall()]
    rows.reverse()
    return rows


def hapus_riwayat_chat(channel_key: str) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM riwayat_chat WHERE channel_key = %s;", (channel_key,))
        conn.commit()
    return {"status": "berhasil", "pesan": "Konteks obrolan channel ini sudah di-reset."}


def simpan_profil_user(platform: str, user_id: str, username: str, kategori: str, fakta: str) -> dict:
    if not user_id:
        return {"status": "gagal", "pesan": "User ID tidak terdeteksi."}
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO profil_user (platform, user_id, username, kategori, fakta)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, username, kategori, fakta;
                """,
                (platform, str(user_id), username[:100], kategori[:50], fakta[:1000]),
            )
            row = cur.fetchone()
        conn.commit()
    return {"status": "tersimpan", "profil": dict(row)}


def ambil_profil_user(platform: str, user_id: str) -> list:
    if not user_id:
        return []
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, username, kategori, fakta
                FROM profil_user
                WHERE platform = %s AND user_id = %s
                ORDER BY id ASC
                LIMIT 25;
                """,
                (platform, str(user_id)),
            )
            return [dict(r) for r in cur.fetchall()]
