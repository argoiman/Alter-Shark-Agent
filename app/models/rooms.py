"""Ruang obrolan AI di web. Maksimal 12 per akun, riwayat tiap ruang terpisah."""
from datetime import timezone

from app.models import db, records

MAX_ROOMS = 12
_COLS = "id, user_id, name, topic, is_default, saran"


def key(room: dict) -> str:
    """Ruang utama memakai kunci lama (dipakai juga oleh /tanya dan Telegram)."""
    return f"user:{room['user_id']}" if room["is_default"] else f"room:{room['id']}"


def default(user_id: int) -> dict:
    row = db.one(f"SELECT {_COLS} FROM chat_rooms WHERE user_id=%s AND is_default", (user_id,))
    if row:
        return row
    db.execute("INSERT INTO chat_rooms (user_id, name, is_default) VALUES (%s,'Utama',TRUE) "
               "ON CONFLICT (user_id) WHERE is_default DO NOTHING", (user_id,))
    return db.one(f"SELECT {_COLS} FROM chat_rooms WHERE user_id=%s AND is_default", (user_id,))


def listing(user_id: int) -> list:
    default(user_id)
    return db.many(f"SELECT {_COLS} FROM chat_rooms WHERE user_id=%s ORDER BY is_default DESC, id", (user_id,))


def get(user_id: int, room_id=None) -> dict:
    """Ruang milik pengguna; ruang orang lain dianggap tidak ada."""
    if not room_id:
        return default(user_id)
    row = db.one(f"SELECT {_COLS} FROM chat_rooms WHERE id=%s AND user_id=%s", (int(room_id), user_id))
    if not row:
        raise LookupError
    return row


def _name(value: str) -> str:
    value = " ".join(str(value or "").split())[:60]
    if not value:
        raise ValueError("Nama ruang wajib diisi.")
    return value


def create(user_id: int, name: str) -> dict:
    if len(listing(user_id)) >= MAX_ROOMS:
        raise ValueError(f"Maksimal {MAX_ROOMS} ruang. Hapus salah satu dulu.")
    return db.one(f"INSERT INTO chat_rooms (user_id, name) VALUES (%s,%s) RETURNING {_COLS}", (user_id, _name(name)))


def update(user_id: int, room_id: int, name: str = None, topic: str = None) -> dict:
    get(user_id, room_id)
    db.execute("UPDATE chat_rooms SET name=COALESCE(%s, name), topic=COALESCE(%s, topic) WHERE id=%s AND user_id=%s",
               (None if name is None else _name(name), None if topic is None else str(topic).strip()[:300],
                room_id, user_id))
    return get(user_id, room_id)


def delete(user_id: int, room_id: int):
    room = get(user_id, room_id)
    if room["is_default"]:
        raise ValueError("Ruang utama tidak bisa dihapus, cukup dibersihkan.")
    records.clear_history(key(room))
    db.execute("DELETE FROM chat_rooms WHERE id=%s AND user_id=%s", (room_id, user_id))


def _utc(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value else None


def search(user_id: int, query: str = "", since=None, until=None, limit: int = 30, offset: int = 0) -> list:
    """Cari obrolan lama di semua ruang milik pengguna."""
    names = {key(r): r["name"] for r in listing(user_id)}
    words = [f"%{w}%" for w in (query or "").split() if len(w) > 1][:6] or ["%"]
    rows = db.many("SELECT channel_key, role, pesan, created_at FROM riwayat_chat WHERE channel_key = ANY(%s) "
                   "AND pesan ILIKE ANY(%s) AND (%s::timestamp IS NULL OR created_at >= %s) "
                   "AND (%s::timestamp IS NULL OR created_at <= %s) ORDER BY id DESC LIMIT %s OFFSET %s",
                   (list(names), words, _utc(since), _utc(since), _utc(until), _utc(until), limit, offset))
    return [{**r, "ruang": names[r["channel_key"]]} for r in rows[::-1]]


def set_suggestions(room_id: int, items: list):
    db.execute("UPDATE chat_rooms SET saran=%s WHERE id=%s", ("\n".join(items), room_id))
