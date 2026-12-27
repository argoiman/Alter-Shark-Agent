import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

def get_connection():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    """Memastikan tabel transaksi tersedia di Neon."""
    query = """
    CREATE TABLE IF NOT EXISTS transaksi (
        id SERIAL PRIMARY KEY,
        keterangan TEXT NOT NULL,
        nominal INTEGER NOT NULL,
        kategori VARCHAR(50) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
        conn.commit()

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