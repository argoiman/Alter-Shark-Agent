import os, hmac, hashlib, json, httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from app.core.auth import require_owner
from app.core import shared
from app.models.extra import q, siapkan, log, memori_server, KONTEKS
from app.models.database import hapus_riwayat_chat

router = APIRouter()

def rahasia(nilai, nama):
    s = os.getenv(nama, "")
    if not s or not hmac.compare_digest(nilai.encode(), s.encode()):
        raise HTTPException(404)

@router.get("/api/admin/users")
def users(o: dict = Depends(require_owner)):
    siapkan()
    return q("SELECT id,display_name,role,suspended FROM users ORDER BY id")

@router.post("/api/admin/users/{uid}/suspend")
def suspend(uid: int, o: dict = Depends(require_owner)):
    q("UPDATE users SET suspended=NOT suspended WHERE id=%s AND role<>'owner'", (uid,))
    q("DELETE FROM web_sessions WHERE user_id=%s AND user_id<>%s", (uid, o["id"]))
    log(f"suspend/aktifkan user {uid}", o["id"])
    return {"status": "ok"}

@router.get("/api/admin/audit")
def audit(o: dict = Depends(require_owner)):
    siapkan()
    return q("SELECT aksi,pelaku,at FROM audit_log WHERE aksi<>'hit' ORDER BY id DESC LIMIT 100")

@router.post("/api/bot/discord")
def discord_pesan(p: dict, req: Request):
    rahasia(req.headers.get("x-worker-secret", ""), "BOT_WORKER_SECRET")
    siapkan()
    ch, g, isi = str(p["channel_id"]), str(p["guild_id"]), p["content"].strip()
    if g not in os.getenv("ALLOWED_DISCORD_GUILD_IDS", "").split(","):
        return {"balasan": None}
    if isi == "!chat":
        q("INSERT INTO chat_sessions(channel_id) VALUES(%s) ON CONFLICT(channel_id) DO UPDATE SET last=NOW()", (ch,))
        return {"balasan": "Sesi chat aktif. Tutup dengan !stopchat (otomatis tutup setelah 15 menit diam)."}
    if isi == "!stopchat":
        q("DELETE FROM chat_sessions WHERE channel_id=%s", (ch,))
        return {"balasan": "Sesi chat ditutup."}
    if isi == "!reset":
        hapus_riwayat_chat(f"dc_ch_{ch}")
        return {"balasan": "Konteks channel direset."}
    if isi.startswith("!catat "):
        q("INSERT INTO server_memory(guild_id,author,isi) VALUES(%s,%s,%s)", (g, p["username"], isi[7:][:1500]))
        return {"balasan": "Tersimpan di pengetahuan server."}
    if not q("UPDATE chat_sessions SET last=NOW() WHERE channel_id=%s AND last>NOW()-INTERVAL '15 minutes' RETURNING channel_id", (ch,)):
        return {"balasan": None}
    KONTEKS.set(memori_server([g]))
    return {"balasan": shared.jalankan_agent(isi, 0, "public", f"dc_ch_{ch}", "discord", str(p["user_id"]), p["username"])}

@router.get("/api/cron/briefing")
def briefing(key: str = ""):
    rahasia(key, "CRON_SECRET")
    rows = q("SELECT t.* FROM tugas t ORDER BY t.id DESC LIMIT 50")
    owner = q("SELECT id FROM users WHERE role='owner' LIMIT 1")
    aktif = [r for r in rows if r.get("user_id") in (None, owner[0]["id"]) and str(r.get("status", "")).lower() != "selesai"]
    pesan = "Briefing pagi\n" + ("\n".join(f"- {r.get('judul') or r.get('deskripsi') or r.get('nama_tugas')}" for r in aktif[:10]) or "Tidak ada tugas pending.")
    httpx.post(f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/sendMessage", json={"chat_id": os.getenv("TELEGRAM_OWNER_CHAT_ID"), "text": pesan}, timeout=20)
    return {"status": "terkirim"}



from app.core.auth import get_current_user

@router.get("/api/catatan")
def catatan(u: dict = Depends(get_current_user)):
    siapkan()
    return q("SELECT id,topik,isi FROM catatan WHERE user_id=%s ORDER BY id DESC", (u["id"],))

@router.post("/api/catatan")
def catat(p: dict, u: dict = Depends(get_current_user)):
    siapkan()
    q("INSERT INTO catatan(user_id,topik,isi) VALUES(%s,%s,%s)", (u["id"], str(p["topik"])[:150], str(p["isi"])[:8000]))
    return {"status": "ok"}

@router.delete("/api/catatan/{cid}")
def hapus_catatan(cid: int, u: dict = Depends(get_current_user)):
    q("DELETE FROM catatan WHERE id=%s AND user_id=%s", (cid, u["id"]))
    return {"status": "ok"}

@router.get("/api/server-memory")
def server_memory(u: dict = Depends(get_current_user)):
    siapkan()
    return q("SELECT m.author,m.isi,m.at FROM server_memory m JOIN user_discord_guilds g ON g.guild_id=m.guild_id WHERE g.user_id=%s ORDER BY m.id DESC LIMIT 100", (u["id"],))

@router.get("/api/analitik")
def analitik(u: dict = Depends(get_current_user)):
    return q("SELECT to_char(created_at,'YYYY-MM') bulan,kategori,SUM(nominal)::bigint total FROM transaksi WHERE user_id=%s GROUP BY 1,2 ORDER BY 1 DESC,3 DESC LIMIT 60", (u["id"],))

@router.post("/api/admin/users/{uid}/role")
def ubah_role(uid: int, o: dict = Depends(require_owner)):
    q("UPDATE users SET role=CASE WHEN role='owner' THEN 'member' ELSE 'owner' END WHERE id=%s AND id<>%s", (uid, o["id"]))
    log(f"ubah role user {uid}", o["id"])
    return {"status": "ok"}
