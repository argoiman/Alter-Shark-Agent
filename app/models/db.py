"""Koneksi Neon PostgreSQL dan migrasi skema. Migrasi hanya menambah, tidak menghapus data."""
import threading
import time
from contextlib import contextmanager

import psycopg2
from psycopg2.extras import RealDictCursor

from app import config

SCHEMA_VERSION = "9.5"
_ready = False


# Koneksi dipakai ulang antar query: membuka koneksi baru tiap query adalah sumber lambat utama.
_idle: list = []
_lock = threading.Lock()
MAX_IDLE = 5
PING_AFTER = 30     # Neon menidurkan database; koneksi yang lama diam dicek dulu


def _connect():
    return psycopg2.connect(config.require("DATABASE_URL"), connect_timeout=10)


def _alive(conn) -> bool:
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        return True
    except Exception:
        return False


def _close(conn):
    try:
        conn.close()
    except Exception:
        pass


def _borrow():
    while True:
        with _lock:
            conn, used = _idle.pop() if _idle else (None, 0)
        if conn is None:
            conn = _connect()
            conn.autocommit = True      # satu query = satu perjalanan, tanpa BEGIN/COMMIT
            return conn
        if not conn.closed and (time.monotonic() - used < PING_AFTER or _alive(conn)):
            return conn
        _close(conn)


def _give_back(conn):
    with _lock:
        if not conn.closed and len(_idle) < MAX_IDLE:
            _idle.append((conn, time.monotonic()))
            return
    _close(conn)


@contextmanager
def _conn():
    conn = _borrow()
    try:
        yield conn
    except Exception:
        _close(conn)        # jangan pakai lagi koneksi yang bermasalah
        raise
    else:
        _give_back(conn)


@contextmanager
def _transaction():
    """Khusus migrasi skema: semua perintah berhasil bersama atau batal bersama."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _run(sql: str, params=None, fetch: str = ""):
    ensure_schema()
    with _conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            if fetch == "one":
                row = cur.fetchone()
                return dict(row) if row else None
            if fetch == "all":
                return [dict(r) for r in cur.fetchall()]
            return cur.rowcount


def one(sql, params=None):
    return _run(sql, params, "one")


def many(sql, params=None):
    return _run(sql, params, "all")


def execute(sql, params=None) -> int:
    return _run(sql, params)


def ensure_schema():
    """Cek versi dulu (1 query) supaya cold start tidak menjalankan seluruh DDL."""
    global _ready
    if _ready:
        return
    with _transaction() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('public.app_settings') IS NOT NULL AS ada")
            if cur.fetchone()["ada"]:
                cur.execute("SELECT value FROM app_settings WHERE key = 'schema_version'")
                row = cur.fetchone()
                if row and row["value"] == SCHEMA_VERSION:
                    _ready = True
                    return
            cur.execute("SELECT pg_advisory_xact_lock(727274)")
            cur.execute(SCHEMA)
            cur.execute(
                "INSERT INTO app_settings (key, value) VALUES ('schema_version', %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (SCHEMA_VERSION,))
    _ready = True


SCHEMA = r"""
CREATE TABLE IF NOT EXISTS app_settings (key VARCHAR(64) PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY, email VARCHAR(255) UNIQUE, password_hash TEXT,
  discord_user_id VARCHAR(64) UNIQUE, discord_username VARCHAR(100) DEFAULT '',
  display_name VARCHAR(100) NOT NULL, role VARCHAR(20) NOT NULL DEFAULT 'member',
  is_active BOOLEAN DEFAULT TRUE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(40);
ALTER TABLE users ADD COLUMN IF NOT EXISTS timezone VARCHAR(40) DEFAULT 'Asia/Jakarta';
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users (LOWER(username));
UPDATE users SET role = 'admin' WHERE role = 'owner';

CREATE TABLE IF NOT EXISTS user_discord_guilds (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  guild_id VARCHAR(64) NOT NULL, guild_name VARCHAR(150) DEFAULT '',
  joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, guild_id));
ALTER TABLE user_discord_guilds ADD COLUMN IF NOT EXISTS is_owner BOOLEAN DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS discord_otp_tickets (
  id SERIAL PRIMARY KEY, code VARCHAR(16) UNIQUE NOT NULL, discord_user_id VARCHAR(64) NOT NULL,
  discord_username VARCHAR(100) DEFAULT '', guild_id VARCHAR(64) DEFAULT '',
  guild_name VARCHAR(150) DEFAULT '', used BOOLEAN DEFAULT FALSE,
  expires_at TIMESTAMP NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE discord_otp_tickets ADD COLUMN IF NOT EXISTS is_owner BOOLEAN DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS web_sessions (
  id SERIAL PRIMARY KEY, token VARCHAR(128) UNIQUE NOT NULL,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TIMESTAMP NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS transaksi (
  id SERIAL PRIMARY KEY, user_id INTEGER, keterangan TEXT NOT NULL, nominal BIGINT NOT NULL,
  kategori VARCHAR(50) NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE transaksi ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE transaksi ADD COLUMN IF NOT EXISTS waktu TIMESTAMPTZ;
UPDATE transaksi SET waktu = created_at AT TIME ZONE 'UTC' WHERE waktu IS NULL;
ALTER TABLE transaksi ALTER COLUMN waktu SET DEFAULT now();
ALTER TABLE transaksi ADD COLUMN IF NOT EXISTS jenis VARCHAR(10) NOT NULL DEFAULT 'keluar';
CREATE INDEX IF NOT EXISTS idx_transaksi_user ON transaksi (user_id, waktu DESC);

CREATE TABLE IF NOT EXISTS tugas (
  id SERIAL PRIMARY KEY, user_id INTEGER, judul TEXT NOT NULL, deskripsi TEXT DEFAULT '',
  deadline VARCHAR(100) DEFAULT 'Belum ditentukan', status VARCHAR(20) DEFAULT 'pending',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE tugas ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE tugas ADD COLUMN IF NOT EXISTS deadline_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_tugas_user ON tugas (user_id);

CREATE TABLE IF NOT EXISTS memori (
  id SERIAL PRIMARY KEY, kategori VARCHAR(50) NOT NULL, isi TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS arsip_file (
  id SERIAL PRIMARY KEY, nama_file TEXT NOT NULL, tipe_file VARCHAR(30) NOT NULL,
  ukuran_kb INTEGER DEFAULT 0, keterangan TEXT DEFAULT '',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);

-- Samakan nama kolom rujukan file lama menjadi nama netral (data tetap utuh).
DO $$
DECLARE lama text;
BEGIN
  SELECT column_name INTO lama FROM information_schema.columns
   WHERE table_schema = 'public' AND table_name = 'arsip_file' AND column_name LIKE '%\_file\_id' LIMIT 1;
  IF lama IS NOT NULL THEN
    EXECUTE format('ALTER TABLE arsip_file RENAME COLUMN %I TO file_ref', lama);
  END IF;
END $$;

ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS file_ref TEXT DEFAULT '';
ALTER TABLE arsip_file ALTER COLUMN file_ref DROP NOT NULL;
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS mime VARCHAR(120) DEFAULT '';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS extracted_text TEXT DEFAULT '';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS source VARCHAR(20) DEFAULT 'lama';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS guild_id VARCHAR(64) DEFAULT '';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS status VARCHAR(12) DEFAULT 'ready';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN DEFAULT FALSE;
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
             AND table_name='arsip_file' AND column_name='is_deleted_by_user') THEN
    EXECUTE 'UPDATE arsip_file SET is_deleted = TRUE WHERE is_deleted_by_user';
  END IF;
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
             AND table_name='arsip_file' AND column_name='extracted_context') THEN
    EXECUTE 'UPDATE arsip_file SET extracted_text = extracted_context WHERE extracted_text = ''''';
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS file_parts (
  file_id INTEGER NOT NULL REFERENCES arsip_file(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, file_ref TEXT NOT NULL, size INTEGER NOT NULL,
  PRIMARY KEY (file_id, seq));

CREATE TABLE IF NOT EXISTS pengetahuan (
  id SERIAL PRIMARY KEY, topik VARCHAR(150) NOT NULL, sumber VARCHAR(150) DEFAULT 'Catatan Pribadi',
  isi TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE pengetahuan ADD COLUMN IF NOT EXISTS guild_id VARCHAR(64) DEFAULT '';
ALTER TABLE pengetahuan ADD COLUMN IF NOT EXISTS user_id INTEGER;
ALTER TABLE pengetahuan ADD COLUMN IF NOT EXISTS author_discord_id VARCHAR(64) DEFAULT '';
ALTER TABLE pengetahuan ADD COLUMN IF NOT EXISTS author_discord_name VARCHAR(100) DEFAULT '';

CREATE TABLE IF NOT EXISTS riwayat_chat (
  id SERIAL PRIMARY KEY, channel_key VARCHAR(120) NOT NULL, user_id VARCHAR(64) DEFAULT '',
  username VARCHAR(100) DEFAULT 'User', role VARCHAR(20) NOT NULL, pesan TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_riwayat_chat_channel ON riwayat_chat (channel_key, id DESC);

CREATE TABLE IF NOT EXISTS profil_user (
  id SERIAL PRIMARY KEY, platform VARCHAR(20) NOT NULL, user_id VARCHAR(64) NOT NULL,
  username VARCHAR(100) DEFAULT '', kategori VARCHAR(50) DEFAULT 'Umum', fakta TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
ALTER TABLE profil_user ADD COLUMN IF NOT EXISTS account_id INTEGER;
UPDATE profil_user p SET account_id = u.id FROM users u
 WHERE p.account_id IS NULL AND p.platform = 'discord' AND u.discord_user_id = p.user_id;

CREATE TABLE IF NOT EXISTS user_sheets (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  sheet_id VARCHAR(120) NOT NULL, url TEXT NOT NULL, name VARCHAR(150) NOT NULL,
  structure TEXT DEFAULT '', created_at TIMESTAMPTZ DEFAULT now(), UNIQUE(user_id, sheet_id));

CREATE TABLE IF NOT EXISTS chat_sessions (
  channel_id VARCHAR(64) PRIMARY KEY, guild_id VARCHAR(64) NOT NULL, started_by VARCHAR(64) NOT NULL,
  start_message_id VARCHAR(32) DEFAULT '0', last_activity TIMESTAMPTZ DEFAULT now(),
  active BOOLEAN DEFAULT TRUE);

CREATE TABLE IF NOT EXISTS guild_messages (
  message_id VARCHAR(32) PRIMARY KEY, guild_id VARCHAR(64) NOT NULL, channel_id VARCHAR(64) NOT NULL,
  author_id VARCHAR(64) NOT NULL, author_name VARCHAR(100) NOT NULL, content TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS idx_guild_messages ON guild_messages (guild_id, created_at DESC);

CREATE TABLE IF NOT EXISTS audit_log (
  id SERIAL PRIMARY KEY, user_id INTEGER, action VARCHAR(60) NOT NULL, detail TEXT DEFAULT '',
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS rate_hits (key VARCHAR(160) NOT NULL, at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS idx_rate_hits ON rate_hits (key, at);

-- Tahap 2
ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS deskripsi TEXT DEFAULT '';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS owner_removed BOOLEAN DEFAULT FALSE;
ALTER TABLE file_parts ADD COLUMN IF NOT EXISTS msg_ref TEXT DEFAULT '';
CREATE TABLE IF NOT EXISTS chat_rooms (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(60) NOT NULL, topic VARCHAR(300) DEFAULT '', is_default BOOLEAN DEFAULT FALSE,
  created_at TIMESTAMPTZ DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS idx_room_default ON chat_rooms (user_id) WHERE is_default;

-- Tahap 3
ALTER TABLE chat_rooms ADD COLUMN IF NOT EXISTS saran TEXT DEFAULT '';
CREATE TABLE IF NOT EXISTS chat_summaries (
  channel_key VARCHAR(120) PRIMARY KEY, ringkasan TEXT NOT NULL, upto_id INTEGER NOT NULL);
-- File yang sudah dihapus pengguna tidak disimpan lagi di database
DELETE FROM arsip_file WHERE is_deleted OR owner_removed;

-- Tahap 3b: pengingat, jadwal, anggaran, utang, batas pakai, pratinjau
ALTER TABLE users ADD COLUMN IF NOT EXISTS briefing BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS batas_harian INTEGER;
ALTER TABLE users ADD COLUMN IF NOT EXISTS kota VARCHAR(60) NOT NULL DEFAULT '';
ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS thumb TEXT NOT NULL DEFAULT '';
ALTER TABLE tugas ADD COLUMN IF NOT EXISTS ingatkan VARCHAR(20) NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS pengingat (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  judul VARCHAR(300) NOT NULL, waktu TIMESTAMPTZ NOT NULL, ulang VARCHAR(10) NOT NULL DEFAULT 'sekali',
  sumber VARCHAR(10) NOT NULL DEFAULT 'manual', ref_id INTEGER, aktif BOOLEAN NOT NULL DEFAULT TRUE,
  dijadwalkan BOOLEAN NOT NULL DEFAULT FALSE, tanggal SMALLINT);
CREATE INDEX IF NOT EXISTS idx_pengingat_waktu ON pengingat (waktu) WHERE aktif;
CREATE TABLE IF NOT EXISTS jadwal (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  hari SMALLINT NOT NULL, mulai TIME NOT NULL, selesai TIME, matkul VARCHAR(120) NOT NULL,
  ruang VARCHAR(60) NOT NULL DEFAULT '', ingatkan INTEGER);
CREATE TABLE IF NOT EXISTS anggaran (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, kategori VARCHAR(50) NOT NULL DEFAULT '',
  batas BIGINT NOT NULL, peringatan VARCHAR(12) NOT NULL DEFAULT '', PRIMARY KEY (user_id, kategori));
CREATE TABLE IF NOT EXISTS utang (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  nama VARCHAR(80) NOT NULL, nominal BIGINT NOT NULL, arah VARCHAR(5) NOT NULL, keterangan VARCHAR(300) DEFAULT '',
  jatuh_tempo DATE, lunas BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS notifikasi (
  id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  teks TEXT NOT NULL, dibaca BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS pemakaian (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, tanggal DATE NOT NULL,
  jumlah INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, tanggal));
CREATE TABLE IF NOT EXISTS galat (
  id SERIAL PRIMARY KEY, tempat VARCHAR(120) NOT NULL, pesan TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now());
"""
