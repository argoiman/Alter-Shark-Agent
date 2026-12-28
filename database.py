import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

def get_connection():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    """Memastikan seluruh tabel transaksi, tugas, memori, arsip, pengetahuan, chat, dan profil tersedia di Neon."""
    queries = [
        """
        CREATE TABLE IF NOT EXISTS transaksi (
            id SERIAL PRIMARY KEY,
            keterangan TEXT NOT NULL,
            nominal INTEGER NOT NULL,
            kategori VARCHAR(50) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS tugas (
            id SERIAL PRIMARY KEY,
            judul TEXT NOT NULL,
            deskripsi TEXT DEFAULT '',
            deadline VARCHAR(100) DEFAULT 'Belum ditentukan',
            status VARCHAR(20) DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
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
        with conn.cursor() as cur:
            for q in queries:
                cur.execute(q)
        conn.commit()

# ================= MODUL TRANSAKSI (FASE 1) =================

def tambah_transaksi(keterangan: str, nominal: int, kategori: str) -> dict:
    query = """
    INSERT INTO transaksi (keterangan, nominal, kategori)
    VALUES (%s, %s, %s)
    RETURNING id, keterangan, nominal, kategori, created_at;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (keterangan, nominal, kategori))
            row = cur.fetchone()
        conn.commit()
    return {
        "status": "berhasil",
        "id": row["id"],
        "keterangan": row["keterangan"],
        "nominal": row["nominal"],
        "kategori": row["kategori"],
    }

def cek_ringkasan_keuangan() -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT COALESCE(SUM(nominal), 0) AS total FROM transaksi;")
            total = cur.fetchone()["total"]

            cur.execute("""
                SELECT keterangan, nominal, kategori, TO_CHAR(created_at, 'DD Mon HH24:MI') AS waktu
                FROM transaksi
                ORDER BY id DESC
                LIMIT 5;
            """)
            terbaru = [dict(r) for r in cur.fetchall()]

    return {
        "total_pengeluaran": int(total),
        "transaksi_terakhir": terbaru,
    }

def ambil_semua_transaksi() -> list:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id, keterangan, nominal, kategori, TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI') AS waktu
                FROM transaksi
                ORDER BY id DESC
                LIMIT 100;
            """)
            return [dict(r) for r in cur.fetchall()]

def hapus_transaksi(transaksi_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM transaksi WHERE id = %s RETURNING id;", (transaksi_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Transaksi ID {transaksi_id} tidak ditemukan."}
    return {"status": "terhapus", "id": transaksi_id}

# ================= MODUL TUGAS & JADWAL (FASE 2) =================

def tambah_tugas(judul: str, deadline: str = "Belum ditentukan", deskripsi: str = "") -> dict:
    query = """
    INSERT INTO tugas (judul, deskripsi, deadline, status)
    VALUES (%s, %s, %s, 'pending')
    RETURNING id, judul, deskripsi, deadline, status;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (judul, deskripsi, deadline))
            row = cur.fetchone()
        conn.commit()
    return {"status": "berhasil", "tugas": dict(row)}

def daftar_tugas(status: str = "pending") -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if status == "semua":
                cur.execute("""
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    ORDER BY id DESC
                    LIMIT 50;
                """)
            else:
                cur.execute("""
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    WHERE status = %s
                    ORDER BY id ASC
                    LIMIT 50;
                """, (status,))
            rows = [dict(r) for r in cur.fetchall()]
    return {"filter_status": status, "jumlah": len(rows), "daftar_tugas": rows}

def selesaikan_tugas(tugas_id: int) -> dict:
    query = """
    UPDATE tugas
    SET status = 'selesai'
    WHERE id = %s
    RETURNING id, judul, status;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (tugas_id,))
            row = cur.fetchone()
        conn.commit()
    if not row:
        return {"status": "gagal", "pesan": f"Tugas dengan ID {tugas_id} tidak ditemukan."}
    return {"status": "berhasil", "tugas": dict(row)}

def hapus_tugas(tugas_id: int) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM tugas WHERE id = %s RETURNING id;", (tugas_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return {"status": "gagal", "pesan": f"Tugas ID {tugas_id} tidak ditemukan."}
    return {"status": "terhapus", "id": tugas_id}

def ambil_semua_tugas() -> list:
    return daftar_tugas("semua")["daftar_tugas"]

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
            cur.execute("""
                SELECT id, kategori, isi, TO_CHAR(created_at, 'YYYY-MM-DD') AS tanggal
                FROM memori
                ORDER BY id ASC
                LIMIT 100;
            """)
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

# ================= MODUL KONTEKS CHAT GRUP/CHANNEL & PERSONALISASI PER USER =================

def simpan_riwayat_chat(channel_key: str, role: str, pesan: str, user_id: str = "", username: str = "User"):
    """Menyimpan pesan ke riwayat percakapan (berbagi konteks dalam 1 channel/grup) & memangkas log lama."""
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
    """Mengambil N pesan terakhir di channel/chat tersebut secara kronologis (terlama ke terbaru)."""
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
    """Menghapus riwayat obrolan pada satu channel/chat tertentu."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM riwayat_chat WHERE channel_key = %s;", (channel_key,))
        conn.commit()
    return {"status": "berhasil", "pesan": "Konteks obrolan channel ini sudah di-reset."}

def simpan_profil_user(platform: str, user_id: str, username: str, kategori: str, fakta: str) -> dict:
    """Menyimpan fakta personalisasi spesifik milik satu individu (terpisah per user_id)."""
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
    """Mengambil catatan personalisasi milik satu user tertentu."""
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
