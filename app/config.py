"""Seluruh konfigurasi dibaca dari environment variables. Tidak ada rahasia di dalam kode."""
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def require(name: str) -> str:
    value = env(name)
    if not value:
        raise RuntimeError(f"Konfigurasi {name} belum diisi.")
    return value


MAX_FILE_BYTES = 15 * 1024 * 1024      # batas satu file di vault
CHUNK_BYTES = 3 * 1024 * 1024          # potongan upload web (di bawah batas request)
SESSION_DAYS = 30
CHAT_IDLE_MINUTES = 15
TIMEZONES = {"Asia/Jakarta": 7, "Asia/Makassar": 8, "Asia/Jayapura": 9}
