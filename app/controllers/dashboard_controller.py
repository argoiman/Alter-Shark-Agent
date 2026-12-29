from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.get("/")
def home():
    return {
        "status": "online",
        "agent": "Alter Shark AI",
        "fase": 4,
        "mode": "webhook" if IS_VERCEL else "polling",
    }


@router.get("/api/bootstrap")
def get_bootstrap(current_user: dict = Depends(get_current_user)):
    """Mengambil seluruh state workspace user dalam satu kali roundtrip HTTP agar cepat di InfinityFree."""
    ensure_db()
    uid = int(current_user["id"])
    is_owner = current_user.get("role") == "owner"

    user_fresh = ambil_user_by_id(uid) or current_user
    guilds = ambil_guild_user(uid)
    transaksi = ambil_semua_transaksi(user_id=uid)
    tugas = ambil_semua_tugas(user_id=uid)
    pengetahuan = ambil_semua_pengetahuan()
    channel_key = f"web_user_{uid}"
    chat_history = ambil_riwayat_chat(channel_key, limit=20)

    total_pengeluaran = sum(int(t.get("nominal", 0)) for t in transaksi)
    per_kategori = {}
    for t in transaksi:
        kat = t.get("kategori") or "Lainnya"
        per_kategori[kat] = per_kategori.get(kat, 0) + int(t.get("nominal", 0))

    tugas_pending = [t for t in tugas if t.get("status") == "pending"]
    tugas_selesai = [t for t in tugas if t.get("status") == "selesai"]

    payload = {
        "user": user_fresh,
        "guilds": guilds,
        "overview": {
            "total_pengeluaran": total_pengeluaran,
            "jumlah_transaksi": len(transaksi),
            "pengeluaran_per_kategori": per_kategori,
            "tugas_pending_count": len(tugas_pending),
            "tugas_selesai_count": len(tugas_selesai),
        },
        "transaksi": transaksi,
        "tugas": tugas,
        "pengetahuan": pengetahuan,
        "chat_history": chat_history,
    }

    if is_owner:
        payload["memori"] = ambil_semua_memori()
        payload["arsip"] = ambil_semua_arsip()

    return payload
