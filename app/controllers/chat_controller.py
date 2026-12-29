from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()
from app.models.extra import q, siapkan
from app.models.database import ambil_riwayat_chat


@router.post("/api/chat")
async def web_chat(payload: ChatPayload, room: int = 0, file: int = 0, current_user: dict = Depends(get_current_user)):
    ensure_db()
    if not payload.pesan.strip():
        raise HTTPException(status_code=400, detail="Pesan tidak boleh kosong.")

    uid = int(current_user["id"])
    is_owner = current_user.get("role") == "owner"
    channel_key = kunci(uid, room)

    from app.models.extra import KONTEKS, konteks_web
    data = konteks_web(uid, payload.pesan)
    if file:
        r = q("SELECT nama_file,isi FROM arsip_file WHERE id=%s AND uploader_id=%s AND NOT hidden", (file, uid))
        if r:
            data = f"[Lampiran pesan ini: {r[0]['nama_file']}]\n{r[0]['isi']}\n" + data
    KONTEKS.set(data)
    balasan = await asyncio.to_thread(
        jalankan_agent,
        payload.pesan.strip(),
        0,
        "private" if is_owner else "member",
        channel_key,
        "web",
        str(uid),
        current_user.get("display_name") or "User",
        uid,
    )
    return {"balasan": balasan}


@router.post("/api/chat/reset")
def reset_web_chat(room: int = 0, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    return hapus_riwayat_chat(kunci(uid, room))


def kunci(uid, room):
    if not room:
        return f"web_user_{uid}"
    if not q("SELECT 1 FROM chat_rooms WHERE id=%s AND user_id=%s", (room, uid)):
        raise HTTPException(404, "Data atau halaman yang dicari tidak ada")
    return f"web_user_{uid}_{room}"

@router.get("/api/chat/history")
def chat_history(room: int = 0, u: dict = Depends(get_current_user)):
    siapkan()
    return ambil_riwayat_chat(kunci(u["id"], room), 30)

@router.get("/api/chat/rooms")
def rooms(u: dict = Depends(get_current_user)):
    siapkan()
    return q("SELECT id,nama FROM chat_rooms WHERE user_id=%s ORDER BY id", (u["id"],))

@router.post("/api/chat/rooms")
def room_baru(p: dict, u: dict = Depends(get_current_user)):
    siapkan()
    return q("INSERT INTO chat_rooms(user_id,nama) VALUES(%s,%s) RETURNING id", (u["id"], str(p["nama"])[:60]))[0]
