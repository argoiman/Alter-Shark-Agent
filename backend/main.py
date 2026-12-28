import os
import json
import asyncio
from contextlib import asynccontextmanager
import httpx
from pydantic import BaseModel
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Depends
from fastapi.responses import Response, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from backend.database import (
    init_db,
    ambil_user_by_id,
    ambil_user_by_email,
    ambil_user_by_discord_id,
    buat_user_email,
    verifikasi_dan_pakai_otp_discord,
    login_atau_daftar_via_discord_ticket,
    bind_discord_ke_user,
    bind_email_ke_user,
    buat_web_session,
    hapus_web_session,
    ambil_guild_user,
    tambah_transaksi,
    ambil_semua_transaksi,
    hapus_transaksi,
    tambah_tugas,
    selesaikan_tugas,
    hapus_tugas,
    ambil_semua_tugas,
    simpan_memori,
    hapus_memori,
    ambil_semua_memori,
    hapus_arsip_file,
    ambil_semua_arsip,
    ambil_arsip_by_id,
    simpan_pengetahuan,
    hapus_pengetahuan,
    ambil_semua_pengetahuan,
    ambil_detail_pengetahuan,
    ambil_riwayat_chat,
    hapus_riwayat_chat,
)
from backend.auth import (
    hash_password,
    verify_password,
    get_current_user,
    require_owner,
    _ekstrak_bearer_token,
)
from backend.sheets_service import auto_catat_transaksi_sheet
from backend.llm import jalankan_agent
from backend.telegram_bot import (
    proses_update_telegram,
    telegram_polling_loop,
    unduh_file_telegram,
    TELEGRAM_API,
)
from backend.discord_service import (
    verifikasi_signature_discord,
    daftarkan_slash_commands,
    proses_interaction_background,
    proses_tombol_otp_ephemeral,
    pasang_panel_otp_di_guild,
)

load_dotenv()
IS_VERCEL = os.getenv("VERCEL") == "1"

_db_ready = False


def ensure_db():
    global _db_ready
    if not _db_ready:
        init_db()
        _db_ready = True


class RegisterEmailPayload(BaseModel):
    email: str
    password: str
    display_name: str


class LoginEmailPayload(BaseModel):
    email: str
    password: str


class DiscordOtpLoginPayload(BaseModel):
    otp_code: str
    display_name: str = ""


class BindDiscordPayload(BaseModel):
    otp_code: str


class BindEmailPayload(BaseModel):
    email: str
    password: str


class SetupOtpGuildPayload(BaseModel):
    guild_id: str


class TransaksiPayload(BaseModel):
    keterangan: str
    nominal: int
    kategori: str = "Lainnya"


class TugasPayload(BaseModel):
    judul: str
    deadline: str = "Belum ditentukan"
    deskripsi: str = ""


class MemoriPayload(BaseModel):
    kategori: str = "Pribadi"
    isi: str


class PengetahuanPayload(BaseModel):
    topik: str
    sumber: str = "Web Command Center"
    isi: str


class ChatPayload(BaseModel):
    pesan: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        ensure_db()
    except Exception as e:
        print(f"[DB Init Warning] {e}")

    task = None
    if not IS_VERCEL:
        task = asyncio.create_task(telegram_polling_loop())

    yield

    if task:
        task.cancel()


app = FastAPI(title="Alter Shark AI Agent API — Fase 4", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "status": "online",
        "agent": "Alter Shark AI",
        "fase": 4,
        "mode": "webhook" if IS_VERCEL else "polling",
    }


# ================= AUTENTIKASI 3 JALUR & ACCOUNT BINDING (FASE 4) =================

@app.post("/api/auth/register")
def auth_register_email(payload: RegisterEmailPayload):
    ensure_db()
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Format email tidak valid.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password minimal 6 karakter.")
    if not payload.display_name.strip():
        raise HTTPException(status_code=400, detail="Nama tampilan wajib diisi.")

    if ambil_user_by_email(email):
        raise HTTPException(status_code=409, detail="Email sudah terdaftar. Silakan login atau bind akun.")

    user = buat_user_email(email, hash_password(payload.password), payload.display_name)
    token = buat_web_session(user["id"])
    return {"status": "berhasil", "token": token, "user": user}


@app.post("/api/auth/login")
def auth_login_email(payload: LoginEmailPayload):
    ensure_db()
    email = payload.email.strip().lower()
    user_row = ambil_user_by_email(email)
    if not user_row or not user_row.get("password_hash"):
        raise HTTPException(status_code=401, detail="Email atau password salah.")
    if not verify_password(payload.password, user_row["password_hash"]):
        raise HTTPException(status_code=401, detail="Email atau password salah.")
    if not user_row.get("is_active", True):
        raise HTTPException(status_code=403, detail="Akun dinonaktifkan.")

    token = buat_web_session(user_row["id"])
    user_public = {
        "id": user_row["id"],
        "email": user_row["email"],
        "discord_user_id": user_row["discord_user_id"],
        "discord_username": user_row["discord_username"],
        "display_name": user_row["display_name"],
        "role": user_row["role"],
    }
    return {"status": "berhasil", "token": token, "user": user_public}


@app.post("/api/auth/discord-otp")
def auth_login_discord_otp(payload: DiscordOtpLoginPayload):
    ensure_db()
    ticket = verifikasi_dan_pakai_otp_discord(payload.otp_code)
    if not ticket:
        raise HTTPException(status_code=401, detail="Kode OTP Discord tidak valid atau sudah kedaluwarsa.")

    user = login_atau_daftar_via_discord_ticket(ticket, display_name_opsional=payload.display_name)
    token = buat_web_session(user["id"])
    return {"status": "berhasil", "token": token, "user": user}


@app.post("/api/auth/bind-discord")
def auth_bind_discord(payload: BindDiscordPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    ticket = verifikasi_dan_pakai_otp_discord(payload.otp_code)
    if not ticket:
        raise HTTPException(status_code=401, detail="Kode OTP Discord tidak valid atau sudah kedaluwarsa.")

    updated_user = bind_discord_ke_user(current_user["id"], ticket)
    return {"status": "berhasil", "pesan": "Akun Discord berhasil ditautkan.", "user": updated_user}


@app.post("/api/auth/bind-email")
def auth_bind_email(payload: BindEmailPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Format email tidak valid.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password minimal 6 karakter.")

    updated_user = bind_email_ke_user(current_user["id"], email, hash_password(payload.password))
    return {"status": "berhasil", "pesan": "Gmail & password berhasil ditautkan.", "user": updated_user}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    token = _ekstrak_bearer_token(request)
    hapus_web_session(token)
    return {"status": "berhasil"}


# ================= SINGLE-ROUNDTRIP BOOTSTRAP API (OPTIMISTIC UI) =================

@app.get("/api/bootstrap")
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


# ================= API OPERASIONAL TERISOLASI PER USER =================

@app.get("/api/transaksi")
def get_transaksi(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_transaksi(user_id=int(current_user["id"]))}


@app.post("/api/transaksi")
def post_transaksi(payload: TransaksiPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = tambah_transaksi(payload.keterangan, payload.nominal, payload.kategori, user_id=uid)
    if current_user.get("role") == "owner":
        auto_catat_transaksi_sheet(payload.keterangan, payload.nominal, payload.kategori)
    return hasil


@app.delete("/api/transaksi/{transaksi_id}")
def delete_transaksi(transaksi_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = hapus_transaksi(transaksi_id, user_id=uid)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


@app.get("/api/tugas")
def get_tugas(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_tugas(user_id=int(current_user["id"]))}


@app.post("/api/tugas")
def post_tugas(payload: TugasPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    return tambah_tugas(payload.judul, payload.deadline, payload.deskripsi, user_id=uid)


@app.patch("/api/tugas/{tugas_id}/selesai")
def patch_tugas_selesai(tugas_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = selesaikan_tugas(tugas_id, user_id=uid)
    if hasil.get("status") != "berhasil":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


@app.delete("/api/tugas/{tugas_id}")
def delete_tugas(tugas_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = hapus_tugas(tugas_id, user_id=uid)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


# ================= API KNOWLEDGE BASE (BACA SEMUA USER, TULIS/HAPUS OWNER) =================

@app.get("/api/pengetahuan")
def get_pengetahuan(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_pengetahuan()}


@app.get("/api/pengetahuan/{pengetahuan_id}")
def get_detail_pengetahuan(pengetahuan_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    item = ambil_detail_pengetahuan(pengetahuan_id)
    if not item:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"data": item}


@app.post("/api/pengetahuan")
def post_pengetahuan(payload: PengetahuanPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return simpan_pengetahuan(payload.topik, payload.isi, payload.sumber)


@app.delete("/api/pengetahuan/{pengetahuan_id}")
def delete_pengetahuan(pengetahuan_id: int, owner_user: dict = Depends(require_owner)):
    ensure_db()
    hasil = hapus_pengetahuan(pengetahuan_id)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


# ================= API KHUSUS OWNER (DISGUISED 404 UNTUK MEMBER) =================

@app.get("/api/memori")
def get_memori(owner_user: dict = Depends(require_owner)):
    ensure_db()
    return {"data": ambil_semua_memori()}


@app.post("/api/memori")
def post_memori(payload: MemoriPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return simpan_memori(payload.kategori, payload.isi)


@app.delete("/api/memori/{memori_id}")
def delete_memori(memori_id: int, owner_user: dict = Depends(require_owner)):
    ensure_db()
    hasil = hapus_memori(memori_id)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


@app.get("/api/arsip")
def get_arsip(owner_user: dict = Depends(require_owner)):
    ensure_db()
    return {"data": ambil_semua_arsip()}


@app.delete("/api/arsip/{arsip_id}")
def delete_arsip(arsip_id: int, owner_user: dict = Depends(require_owner)):
    ensure_db()
    hasil = hapus_arsip_file(arsip_id)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


@app.get("/api/file/{arsip_id}")
def proxy_file_telegram(arsip_id: int, owner_user: dict = Depends(require_owner)):
    """Perantara aman untuk mengunduh/menampilkan file arsip Vault khusus Owner."""
    ensure_db()
    arsip = ambil_arsip_by_id(arsip_id)
    if not arsip:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        file_bytes = unduh_file_telegram(arsip["telegram_file_id"])
        mime_map = {
            "foto": "image/jpeg",
            "audio": "audio/mpeg",
            "voice": "audio/ogg",
            "video": "video/mp4",
        }
        media_type = mime_map.get(arsip["tipe_file"], "application/octet-stream")
        return Response(
            content=file_bytes,
            media_type=media_type,
            headers={"Content-Disposition": f'inline; filename="{arsip["nama_file"]}"'},
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gagal mengambil file dari Telegram: {e}")


@app.post("/api/discord/setup-otp-channel")
def api_setup_otp_channel(payload: SetupOtpGuildPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return pasang_panel_otp_di_guild(payload.guild_id.strip())


# ================= API WEB AI CHAT TERISOLASI PER USER =================

@app.post("/api/chat")
async def web_chat(payload: ChatPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    if not payload.pesan.strip():
        raise HTTPException(status_code=400, detail="Pesan tidak boleh kosong.")

    uid = int(current_user["id"])
    is_owner = current_user.get("role") == "owner"
    channel_key = f"web_user_{uid}"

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


@app.post("/api/chat/reset")
def reset_web_chat(current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    return hapus_riwayat_chat(f"web_user_{uid}")


# ================= ENDPOINT WEBHOOK TELEGRAM =================

@app.get("/setup-webhook")
def setup_webhook(request: Request):
    """Buka URL ini sekali di browser setelah deploy ke Vercel untuk mendaftarkan webhook Telegram."""
    init_db()
    base_url = str(request.base_url).rstrip("/").replace("http://", "https://")
    webhook_url = f"{base_url}/webhook/telegram"
    res = httpx.get(
        f"{TELEGRAM_API}/setWebhook",
        params={
            "url": webhook_url,
            "allowed_updates": '["message", "channel_post"]',
        },
    )
    return {
        "webhook_url": webhook_url,
        "telegram_response": res.json(),
    }


@app.post("/webhook/telegram")
def telegram_webhook(update: dict):
    """Menerima pesan, foto, dokumen, audio/video, dan channel post langsung dari Telegram saat di Vercel."""
    try:
        proses_update_telegram(update)
    except Exception as e:
        print(f"[Webhook Error] {e}")

    return {"ok": True}


# ================= ENDPOINT BOT DISCORD (SLASH COMMANDS + EPHEMERAL OTP) =================

@app.get("/setup-discord-commands")
def setup_discord_commands():
    """Buka URL ini sekali di browser untuk mendaftarkan Slash Commands (/tanya, /cuaca, /search, /materi, /profil, /reset_chat, /setup_otp)."""
    init_db()
    return daftarkan_slash_commands()


@app.post("/webhook/discord")
@app.post("/api/discord/interactions")
async def discord_webhook(request: Request, background_tasks: BackgroundTasks):
    """Menerima Discord HTTP Interactions (Ed25519 + Ephemeral OTP Button + Deferred Slash Commands)."""
    raw_body = await request.body()
    signature = request.headers.get("X-Signature-Ed25519", "")
    timestamp = request.headers.get("X-Signature-Timestamp", "")

    if not verifikasi_signature_discord(raw_body, signature, timestamp):
        raise HTTPException(status_code=401, detail="Invalid Discord request signature")

    payload = json.loads(raw_body.decode("utf-8"))
    interaction_type = payload.get("type")

    # Type 1: PING verifikasi URL dari Discord Developer Portal
    if interaction_type == 1:
        return JSONResponse(content={"type": 1})

    # Type 3: MESSAGE_COMPONENT (Klik tombol "Ambil Kode OTP Login" -> balasan Ephemeral instan)
    if interaction_type == 3:
        ensure_db()
        custom_id = (payload.get("data") or {}).get("custom_id", "")
        if custom_id == "ambil_otp_login":
            return JSONResponse(content=proses_tombol_otp_ephemeral(payload))
        return JSONResponse(content={"type": 4, "data": {"flags": 64, "content": "Tombol tidak dikenali."}})

    # Type 2: APPLICATION_COMMAND (/tanya, /cuaca, /search, /materi, /profil, /reset_chat, /setup_otp)
    if interaction_type == 2:
        ensure_db()
        background_tasks.add_task(proses_interaction_background, payload)
        return JSONResponse(content={"type": 5})

    return JSONResponse(content={"type": 1})
