"""Saran quick chat: dari jawaban AI terakhir, dilengkapi keadaan data saat ini. Tanpa panggilan model."""
from app.models import records
from app.services import timeutil


def current(user: dict, room: dict) -> list:
    saved = [s for s in (room.get("saran") or "").split("\n") if s]
    return (saved or _from_data(user, room))[:3]


def _from_data(user: dict, room: dict) -> list:
    tz = user.get("timezone") or "Asia/Jakarta"
    now = timeutil.sekarang(tz)
    out = []
    if not room["is_default"]:
        out.append(f"Jelasin inti {room['topic'] or room['name']}"[:60])
    pending = records.tasks(user["id"], "pending", 1)
    if pending:
        out.append(f"Bantu beresin {pending[0]['judul']}"[:60])
    if now.hour < 11:
        out.append("Hari ini gw ada apa aja?")
    elif now.hour >= 18:
        out.append("Rekap pengeluaran hari ini")
    else:
        out.append("Catat pengeluaran barusan")
    out += ["Kemarin kita bahas apa?", "Ringkas keuangan bulan ini"]
    return out
