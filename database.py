import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

def get_connection():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    """Memastikan tabel transaksi, tugas, memori, arsip_file, dan pengetahuan tersedia di Neon."""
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
    ]
    with get_connection() as conn:
        with conn.cursor() as cur:
            for q in queries:
                cur.execute(q)
        conn.commit()

# ================= MODUL TRANSAKSI (FASE 1) =================

def tambah_transaksi(keterangan: str, nominal: int, kategori: str) -> dict:
    """Menyimpan pengeluaran baru ke database Neon."""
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
    """Menghitung total pengeluaran dan mengambil 5 transaksi terakhir."""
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
    """Untuk endpoint JSON Web Dashboard InfinityFree."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id, keterangan, nominal, kategori, TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI') AS waktu
                FROM transaksi
                ORDER BY id DESC
                LIMIT 50;
            """)
            return [dict(r) for r in cur.fetchall()]

# ================= MODUL TUGAS & JADWAL (FASE 2) =================

def tambah_tugas(judul: str, deadline: str = "Belum ditentukan", deskripsi: str = "") -> dict:
    """Menyimpan tugas atau jadwal baru ke Neon."""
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
    """Mengambil daftar tugas berdasarkan status ('pending', 'selesai', atau 'semua')."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if status == "semua":
                cur.execute("""
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    ORDER BY id DESC
                    LIMIT 30;
                """)
            else:
                cur.execute("""
                    SELECT id, judul, deskripsi, deadline, status, TO_CHAR(created_at, 'DD Mon HH24:MI') AS dibuat
                    FROM tugas
                    WHERE status = %s
                    ORDER BY id ASC
                    LIMIT 30;
                """, (status,))
            rows = [dict(r) for r in cur.fetchall()]
    return {"filter_status": status, "jumlah": len(rows), "daftar_tugas": rows}

def selesaikan_tugas(tugas_id: int) -> dict:
    """Menandai tugas sebagai selesai berdasarkan ID-nya."""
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

def ambil_semua_tugas() -> list:
    """Untuk endpoint JSON Web Dashboard."""
    return daftar_tugas("semua")["daftar_tugas"]

# ================= MODUL LONG-TERM MEMORY (FASE 2) =================

def simpan_memori(kategori: str, isi: str) -> dict:
    """Menyimpan fakta atau preferensi jangka panjang pengguna ke Neon."""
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
    """Mengambil seluruh memori jangka panjang untuk dimuat ke System Prompt AI."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id, kategori, isi, TO_CHAR(created_at, 'YYYY-MM-DD') AS tanggal
                FROM memori
                ORDER BY id ASC
                LIMIT 50;
            """)
            return [dict(r) for r in cur.fetchall()]

def hapus_memori(memori_id: int) -> dict:
    """Menghapus memori jangka panjang berdasarkan ID."""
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
    """Menyimpan metadata file (tanpa file biner) yang diarsipkan ke Telegram Vault."""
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
    """Mencari file yang pernah diunggah berdasarkan nama file atau keterangan."""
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
                    LIMIT 20;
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
                    LIMIT 20;
                    """
                )
            rows = [dict(r) for r in cur.fetchall()]
    return {"jumlah": len(rows), "daftar_file": rows}

def ambil_arsip_by_id(arsip_id: int) -> dict | None:
    """Mengambil detail satu file arsip termasuk telegram_file_id untuk dikirim ulang."""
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

def ambil_semua_arsip() -> list:
    """Untuk endpoint JSON Web Dashboard (tanpa mengekspos token)."""
    return cari_arsip_file("")["daftar_file"]

# ================= MODUL KNOWLEDGE BASE / MATERI PUBLIK & PRIVAT (FASE 3) =================

def simpan_pengetahuan(topik: str, isi: str, sumber: str = "Catatan User") -> dict:
    """Menyimpan materi kuliah, rangkuman dokumen, atau catatan ke Knowledge Base Neon."""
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
    """Mencari materi atau catatan di Knowledge Base (bisa diakses oleh Telegram maupun Bot Discord publik)."""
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
                    LIMIT 5;
                    """,
                    (pola, pola, pola),
                )
            else:
                cur.execute(
                    """
                    SELECT id, topik, sumber, LEFT(isi, 500) AS ringkasan, TO_CHAR(created_at, 'DD Mon YYYY') AS tanggal
                    FROM pengetahuan
                    ORDER BY id DESC
                    LIMIT 10;
                    """
                )
            rows = [dict(r) for r in cur.fetchall()]
    return {"jumlah": len(rows), "hasil_materi": rows}

def ambil_semua_pengetahuan() -> list:
    """Untuk endpoint JSON Web Dashboard."""
    return cari_pengetahuan("")["hasil_materi"]