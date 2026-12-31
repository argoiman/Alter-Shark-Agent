"""Waktu nyata: semua disimpan sebagai TIMESTAMPTZ, ditampilkan sesuai zona pengguna."""
import re
from datetime import datetime, timedelta, timezone

from app.config import TIMEZONES

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
NAMA_ZONA = {7: "WIB", 8: "WITA", 9: "WIT"}


def zona(nama: str = "") -> timezone:
    return timezone(timedelta(hours=TIMEZONES.get(nama, 7)))


def sekarang(nama_zona: str = "") -> datetime:
    return datetime.now(zona(nama_zona))


def format_waktu(dt: datetime | None, nama_zona: str = "") -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:                      # data lama disimpan sebagai UTC
        dt = dt.replace(tzinfo=timezone.utc)
    lokal = dt.astimezone(zona(nama_zona))
    jam = TIMEZONES.get(nama_zona, 7)
    return (f"{HARI[lokal.weekday()]}, {lokal.day} {BULAN[lokal.month - 1]} {lokal.year}, "
            f"{lokal:%H.%M} {NAMA_ZONA[jam]}")


def parse_lokal(teks: str, nama_zona: str = "") -> datetime:
    """Menerima hanya format tanggal pasti, mis. 2026-12-30T17:00. Teks relatif ditolak."""
    teks = (teks or "").strip().replace(" ", "T")
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", teks):
        raise ValueError("Waktu harus berformat YYYY-MM-DDTHH:MM, bukan kata seperti 'hari ini' atau 'besok'.")
    dt = datetime.fromisoformat(teks)
    return dt if dt.tzinfo else dt.replace(tzinfo=zona(nama_zona))


_JAM = re.compile(r"\b(?:jam|pukul)\s*(\d{1,2})(?:[.:](\d{2}))?", re.I)
_PENANDA = re.compile(r"\b(pagi|siang|sore|petang|malam|malem|subuh|am|pm|wib|wita|wit)\b", re.I)


def jam_ambigu(pesan: str) -> str:
    """Mengembalikan jam yang belum jelas pagi/sorenya (mis. 'jam 5'), atau string kosong."""
    pesan = pesan or ""
    if _PENANDA.search(pesan):
        return ""
    for cocok in _JAM.finditer(pesan):
        angka = cocok.group(1)
        if 1 <= int(angka) <= 12 and not angka.startswith("0"):
            return angka
    return ""
