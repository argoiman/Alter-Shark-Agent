import os
import io
import json
import asyncio
from datetime import datetime, timezone, timedelta
from contextlib import asynccontextmanager
import httpx
from pypdf import PdfReader
from pydantic import BaseModel
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Depends
from fastapi.responses import Response, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from database import (
    init_db,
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
    simpan_arsip_file,
    hapus_arsip_file,
    ambil_semua_arsip,
    ambil_arsip_by_id,
    simpan_pengetahuan,
    hapus_pengetahuan,
    ambil_semua_pengetahuan,
    ambil_detail_pengetahuan,
    hapus_riwayat_chat,
)
from sheets_service import auto_catat_arsip_sheet, auto_catat_transaksi_sheet
from llm import jalankan_agent, jalankan_agent_gambar
from discord_service import (
    verifikasi_signature_discord,
    daftarkan_slash_commands,
    proses_interaction_background,
)

load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
TELEGRAM_FILE_API = f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}"
IS_VERCEL = os.getenv("VERCEL") == "1"
MAX_BOT_DOWNLOAD_BYTES = 20 * 1024 * 1024

_db_ready = False

def ensure_db():
    global _db_ready
    if not _db_ready:
        init_db()
        _db_ready = True

def verifikasi_dashboard_pin(request: Request):
    """Keamanan opsional untuk Web Command Center (aktif jika DASHBOARD_PIN diisi di Vercel)."""
    pin_server = os.getenv("DASHBOARD_PIN", "").strip()
    if not pin_server:
        return True
    pin_client = (
        request.headers.get("X-Dashboard-Pin", "").strip()
        or request.query_params.get("pin", "").strip()
    )
    if pin_client != pin_server:
        raise HTTPException(status_code=401, detail="PIN Dashboard salah atau diperlukan.")
    return True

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
    channel_key: str = "web_argo"

def _backup_ke_vault(from_chat_id: int, message_id: int) -> int:
    """Menyalin pesan/file ke Private Channel Vault dan mengembalikan message_id di Vault."""
    vault_id = os.getenv("TELEGRAM_VAULT_CHANNEL_ID", "").strip()
    if not vault_id:
        return 0
    try:
        res = httpx.post(
            f"{TELEGRAM_API}/copyMessage",
            json={
                "chat_id": vault_id,
                "from_chat_id": from_chat_id,
                "message_id": message_id,
            },
            timeout=15.0,
        )
        data = res.json()
        if data.get("ok"):
            return data["result"]["message_id"]
        print(f"[Vault Warning] Gagal copy ke Vault: {data}")
    except Exception as e:
        print(f"[Vault Error] {e}")
    return 0

def _unduh_file_telegram(file_id: str) -> bytes:
    """Mengunduh byte file dari server Telegram (maks 20 MB)."""
    info_res = httpx.get(f"{TELEGRAM_API}/getFile", params={"file_id": file_id}, timeout=15.0)
    info_data = info_res.json()
    if not info_data.get("ok"):
        raise RuntimeError(f"getFile gagal: {info_data}")
    file_path = info_data["result"]["file_path"]
    file_res = httpx.get(f"{TELEGRAM_FILE_API}/{file_path}", timeout=25.0)
    file_res.raise_for_status()
    return file_res.content

def _ekstrak_teks_dokumen(nama_file: str, mime_type: str, file_bytes: bytes) -> str:
    """Mengekstrak teks dari file PDF atau file berbasis teks/kode."""
    nama_lower = nama_file.lower()
    if nama_lower.endswith(".pdf") or mime_type == "application/pdf":
        reader = PdfReader(io.BytesIO(file_bytes))
        potongan = []
        total_karakter = 0
        for idx, page in enumerate(reader.pages):
            teks = page.extract_text() or ""
            if teks.strip():
                potongan.append(f"--- Halaman {idx + 1} ---\n{teks}")
                total_karakter += len(teks)
            if total_karakter >= 25000:
                potongan.append("\n[...isi halaman berikutnya dipotong agar ringkas...]")
                break
        return "\n".join(potongan)

    ekstensi_teks = (".txt", ".md", ".csv", ".json", ".py", ".sql", ".html", ".css", ".js", ".xml", ".yaml", ".yml", ".log")
    if nama_lower.endswith(ekstensi_teks) or mime_type.startswith("text/"):
        return file_bytes.decode("utf-8", errors="replace")[:25000]

    return ""

def proses_update_telegram(update: dict):
    """Menangani teks, foto struk, dokumen, audio/voice/video (maks 20 MB), serta deteksi ID Private Channel."""
    ensure_db()

    # 1. Helper deteksi ID Private Channel jika user mengetik /id di dalam channel
    channel_post = update.get("channel_post")
    if channel_post:
        ch_id = channel_post["chat"]["id"]
        ch_title = channel_post["chat"].get("title", "Private Channel")
        ch_text = (channel_post.get("text") or "").strip()
        if ch_text == "/id":
            httpx.post(
                f"{TELEGRAM_API}/sendMessage",
                json={
                    "chat_id": ch_id,
                    "text": f"ID Channel '{ch_title}': `{ch_id}`\nMasukkan angka ini ke TELEGRAM_VAULT_CHANNEL_ID di Vercel.",
                    "parse_mode": "Markdown",
                },
                timeout=15.0,
            )
        return

    message = update.get("message")
    if not message:
        return

    chat_id = message["chat"]["id"]
    message_id = message["message_id"]
    caption = (message.get("caption") or "").strip()
    from_user = message.get("from") or {}
    tg_user_id = str(from_user.get("id") or chat_id)
    tg_username = from_user.get("first_name") or from_user.get("username") or "Argo"
    channel_key = f"tg_{chat_id}"

    # 2. Helper deteksi ID jika user mem-forward pesan dari Private Channel ke bot
    forward_origin = message.get("forward_origin") or {}
    if forward_origin.get("type") == "channel":
        origin_chat = forward_origin.get("chat", {})
        origin_id = origin_chat.get("id")
        origin_title = origin_chat.get("title", "Private Channel")
        if origin_id and ((message.get("text") or "").strip() == "/id" or not os.getenv("TELEGRAM_VAULT_CHANNEL_ID")):
            httpx.post(
                f"{TELEGRAM_API}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": (
                        f"ID Private Channel terdeteksi!\n"
                        f"Nama: {origin_title}\n"
                        f"Channel ID: `{origin_id}`\n\n"
                        f"Tempel angka tersebut ke Environment Variable `TELEGRAM_VAULT_CHANNEL_ID` di Vercel."
                    ),
                    "parse_mode": "Markdown",
                },
                timeout=15.0,
            )
            return

    # 3. Handler FOTO (Struk Belanja / Gambar Apapun)
    if "photo" in message:
        foto_terbesar = message["photo"][-1]
        file_id = foto_terbesar["file_id"]
        ukuran_kb = round(foto_terbesar.get("file_size", 0) / 1024)
        wib = timezone(timedelta(hours=7))
        nama_file = f"foto_{datetime.now(wib).strftime('%Y%m%d_%H%M%S')}.jpg"

        vault_msg_id = _backup_ke_vault(chat_id, message_id)
        arsip = simpan_arsip_file(
            nama_file=nama_file,
            tipe_file="foto",
            ukuran_kb=ukuran_kb,
            telegram_file_id=file_id,
            vault_message_id=vault_msg_id,
            keterangan=caption or "Foto diunggah via Telegram",
        )
        auto_catat_arsip_sheet(nama_file, "foto", ukuran_kb, file_id, caption or "Foto Telegram")
        arsip_id = arsip["arsip"]["id"]

        try:
            img_bytes = _unduh_file_telegram(file_id)
            prompt_foto = caption or "Tolong periksa foto ini."
            balasan_ai = jalankan_agent_gambar(
                prompt_foto,
                img_bytes,
                mime_type="image/jpeg",
                chat_id=chat_id,
                channel_key=channel_key,
                platform="telegram",
                user_id=tg_user_id,
                username=tg_username,
            )
        except Exception as e:
            balasan_ai = f"Foto berhasil disimpan ke arsip, tetapi gagal diunduh untuk analisis: {e}"

        status_vault = "Tersimpan di Vault" if vault_msg_id else "Vault belum diset"
        balasan_akhir = f"[Arsip #{arsip_id} | {status_vault}]\n\n{balasan_ai}"

        httpx.post(
            f"{TELEGRAM_API}/sendMessage",
            json={"chat_id": chat_id, "text": balasan_akhir},
            timeout=20.0,
        )
        return

    # 4. Handler DOKUMEN / FILE APAPUN (PDF, TXT, CSV, ZIP, PY, DOCX, dll. Maks 20 MB)
    if "document" in message:
        doc = message["document"]
        file_id = doc["file_id"]
        nama_file = doc.get("file_name", "dokumen_tanpa_nama")
        mime_type = doc.get("mime_type", "application/octet-stream")
        file_size = doc.get("file_size", 0)
        ukuran_kb = round(file_size / 1024)

        vault_msg_id = _backup_ke_vault(chat_id, message_id)
        arsip = simpan_arsip_file(
            nama_file=nama_file,
            tipe_file="dokumen",
            ukuran_kb=ukuran_kb,
            telegram_file_id=file_id,
            vault_message_id=vault_msg_id,
            keterangan=caption or f"Dokumen ({mime_type})",
        )
        auto_catat_arsip_sheet(nama_file, "dokumen", ukuran_kb, file_id, caption or mime_type)
        arsip_id = arsip["arsip"]["id"]
        status_vault = "Tersimpan di Vault" if vault_msg_id else "Vault belum diset"

        if file_size > MAX_BOT_DOWNLOAD_BYTES:
            balasan_akhir = (
                f"[Arsip #{arsip_id} | {status_vault}]\n"
                f"File '{nama_file}' ({round(ukuran_kb / 1024, 1)} MB) sudah diamankan ke arsip & Vault, "
                f"tetapi ukurannya melebihi batas baca otomatis Bot API (20 MB)."
            )
        else:
            try:
                file_bytes = _unduh_file_telegram(file_id)
                if mime_type.startswith("image/"):
                    balasan_ai = jalankan_agent_gambar(
                        caption or f"Analisis gambar dokumen '{nama_file}' ini.",
                        file_bytes,
                        mime_type=mime_type,
                        chat_id=chat_id,
                        channel_key=channel_key,
                        platform="telegram",
                        user_id=tg_user_id,
                        username=tg_username,
                    )
                else:
                    teks_dokumen = _ekstrak_teks_dokumen(nama_file, mime_type, file_bytes)
                    if teks_dokumen.strip():
                        perintah = caption or "Rangkum isi penting dokumen ini secara jelas dan terstruktur."
                        prompt_doc = (
                            f"Pengguna baru saja mengunggah file '{nama_file}' (Arsip #{arsip_id}).\n"
                            f"Permintaan pengguna: {perintah}\n\n"
                            f"ISI DOKUMEN:\n{teks_dokumen}"
                        )
                        balasan_ai = jalankan_agent(
                            prompt_doc,
                            chat_id=chat_id,
                            mode="private",
                            channel_key=channel_key,
                            platform="telegram",
                            user_id=tg_user_id,
                            username=tg_username,
                        )
                    else:
                        balasan_ai = (
                            f"File '{nama_file}' ({ukuran_kb} KB) berhasil diarsipkan. "
                            f"Kapan pun butuh file ini lagi, bilang saja 'kirim ulang arsip nomor {arsip_id}'."
                        )
            except Exception as e:
                balasan_ai = f"File berhasil diarsipkan, namun terjadi kendala saat membaca isinya: {e}"

            balasan_akhir = f"[Arsip #{arsip_id} | {status_vault}]\n\n{balasan_ai}"

        httpx.post(
            f"{TELEGRAM_API}/sendMessage",
            json={"chat_id": chat_id, "text": balasan_akhir},
            timeout=20.0,
        )
        return

    # 5. Handler AUDIO (.mp3/.wav), VOICE NOTE, & VIDEO (Maks 20 MB)
    for media_key, tipe_label, ext_default in [
        ("audio", "audio", ".mp3"),
        ("voice", "voice", ".ogg"),
        ("video", "video", ".mp4"),
    ]:
        if media_key in message:
            media_obj = message[media_key]
            file_id = media_obj["file_id"]
            wib = timezone(timedelta(hours=7))
            nama_default = f"{tipe_label}_{datetime.now(wib).strftime('%Y%m%d_%H%M%S')}{ext_default}"
            nama_file = media_obj.get("file_name") or media_obj.get("title") or nama_default
            file_size = media_obj.get("file_size", 0)
            ukuran_kb = round(file_size / 1024)
            durasi = media_obj.get("duration", 0)

            vault_msg_id = _backup_ke_vault(chat_id, message_id)
            arsip = simpan_arsip_file(
                nama_file=nama_file,
                tipe_file=tipe_label,
                ukuran_kb=ukuran_kb,
                telegram_file_id=file_id,
                vault_message_id=vault_msg_id,
                keterangan=caption or f"File {tipe_label} ({durasi} detik)",
            )
            auto_catat_arsip_sheet(nama_file, tipe_label, ukuran_kb, file_id, caption or f"{tipe_label} ({durasi}s)")
            arsip_id = arsip["arsip"]["id"]
            status_vault = "Tersimpan di Vault" if vault_msg_id else "Vault belum diset"

            balasan_akhir = (
                f"[Arsip #{arsip_id} | {status_vault}]\n\n"
                f"File {tipe_label} '{nama_file}' ({ukuran_kb} KB, {durasi} detik) udah gw simpen ke arsip. "
                f"Kapan pun lu butuh lagi, tinggal bilang 'kirim ulang arsip nomor {arsip_id}'."
            )
            httpx.post(
                f"{TELEGRAM_API}/sendMessage",
                json={"chat_id": chat_id, "text": balasan_akhir},
                timeout=20.0,
            )
            return

    # 6. Handler PESAN TEKS BIASA
    if "text" in message:
        user_text = message["text"]
        balasan = jalankan_agent(
            user_text,
            chat_id=chat_id,
            mode="private",
            channel_key=channel_key,
            platform="telegram",
            user_id=tg_user_id,
            username=tg_username,
        )
        httpx.post(
            f"{TELEGRAM_API}/sendMessage",
            json={"chat_id": chat_id, "text": balasan},
            timeout=20.0,
        )

async def telegram_polling_loop():
    """Mendengarkan chat masuk dari @go_alter_shark_bot secara real-time (untuk lokal/Codespaces)."""
    offset = 0
    async with httpx.AsyncClient(timeout=35.0) as client:
        await client.get(f"{TELEGRAM_API}/deleteWebhook")
        print("Bot Telegram @go_alter_shark_bot siap menerima pesan (Mode Polling)!")

        while True:
            try:
                res = await client.get(
                    f"{TELEGRAM_API}/getUpdates",
                    params={"offset": offset, "timeout": 25},
                )
                data = res.json()

                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    await asyncio.to_thread(proses_update_telegram, update)
            except Exception as e:
                print(f"[Polling Error] {e}")
                await asyncio.sleep(3)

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

app = FastAPI(title="Alter Shark AI Agent API", lifespan=lifespan)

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
        "mode": "webhook" if IS_VERCEL else "polling",
        "pin_protected": bool(os.getenv("DASHBOARD_PIN", "").strip()),
    }

# ================= API WEB COMMAND CENTER (FASE 4) =================

@app.post("/api/auth/verify", dependencies=[Depends(verifikasi_dashboard_pin)])
def auth_verify():
    return {"status": "ok", "pesan": "Akses Web Command Center terverifikasi."}

@app.get("/api/overview", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_overview():
    ensure_db()
    transaksi = ambil_semua_transaksi()
    tugas = ambil_semua_tugas()
    memori = ambil_semua_memori()
    arsip = ambil_semua_arsip()
    pengetahuan = ambil_semua_pengetahuan()

    total_pengeluaran = sum(int(t.get("nominal", 0)) for t in transaksi)
    per_kategori = {}
    for t in transaksi:
        kat = t.get("kategori") or "Lainnya"
        per_kategori[kat] = per_kategori.get(kat, 0) + int(t.get("nominal", 0))

    tugas_pending = [t for t in tugas if t.get("status") == "pending"]
    tugas_selesai = [t for t in tugas if t.get("status") == "selesai"]

    return {
        "total_pengeluaran": total_pengeluaran,
        "jumlah_transaksi": len(transaksi),
        "pengeluaran_per_kategori": per_kategori,
        "tugas_pending_count": len(tugas_pending),
        "tugas_selesai_count": len(tugas_selesai),
        "tugas_terdekat": tugas_pending[:5],
        "jumlah_memori": len(memori),
        "jumlah_arsip": len(arsip),
        "jumlah_pengetahuan": len(pengetahuan),
    }

@app.get("/api/transaksi", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_transaksi():
    ensure_db()
    return {"data": ambil_semua_transaksi()}

@app.post("/api/transaksi", dependencies=[Depends(verifikasi_dashboard_pin)])
def post_transaksi(payload: TransaksiPayload):
    ensure_db()
    hasil = tambah_transaksi(payload.keterangan, payload.nominal, payload.kategori)
    auto_catat_transaksi_sheet(payload.keterangan, payload.nominal, payload.kategori)
    return hasil

@app.delete("/api/transaksi/{transaksi_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def delete_transaksi(transaksi_id: int):
    ensure_db()
    return hapus_transaksi(transaksi_id)

@app.get("/api/tugas", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_tugas():
    ensure_db()
    return {"data": ambil_semua_tugas()}

@app.post("/api/tugas", dependencies=[Depends(verifikasi_dashboard_pin)])
def post_tugas(payload: TugasPayload):
    ensure_db()
    return tambah_tugas(payload.judul, payload.deadline, payload.deskripsi)

@app.patch("/api/tugas/{tugas_id}/selesai", dependencies=[Depends(verifikasi_dashboard_pin)])
def patch_tugas_selesai(tugas_id: int):
    ensure_db()
    return selesaikan_tugas(tugas_id)

@app.delete("/api/tugas/{tugas_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def delete_tugas(tugas_id: int):
    ensure_db()
    return hapus_tugas(tugas_id)

@app.get("/api/memori", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_memori():
    ensure_db()
    return {"data": ambil_semua_memori()}

@app.post("/api/memori", dependencies=[Depends(verifikasi_dashboard_pin)])
def post_memori(payload: MemoriPayload):
    ensure_db()
    return simpan_memori(payload.kategori, payload.isi)

@app.delete("/api/memori/{memori_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def delete_memori(memori_id: int):
    ensure_db()
    return hapus_memori(memori_id)

@app.get("/api/arsip", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_arsip():
    ensure_db()
    return {"data": ambil_semua_arsip()}

@app.delete("/api/arsip/{arsip_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def delete_arsip(arsip_id: int):
    ensure_db()
    return hapus_arsip_file(arsip_id)

@app.get("/api/pengetahuan", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_pengetahuan():
    ensure_db()
    return {"data": ambil_semua_pengetahuan()}

@app.get("/api/pengetahuan/{pengetahuan_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def get_detail_pengetahuan(pengetahuan_id: int):
    ensure_db()
    item = ambil_detail_pengetahuan(pengetahuan_id)
    if not item:
        raise HTTPException(status_code=404, detail="Materi tidak ditemukan.")
    return {"data": item}

@app.post("/api/pengetahuan", dependencies=[Depends(verifikasi_dashboard_pin)])
def post_pengetahuan(payload: PengetahuanPayload):
    ensure_db()
    return simpan_pengetahuan(payload.topik, payload.isi, payload.sumber)

@app.delete("/api/pengetahuan/{pengetahuan_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def delete_pengetahuan(pengetahuan_id: int):
    ensure_db()
    return hapus_pengetahuan(pengetahuan_id)

@app.post("/api/chat", dependencies=[Depends(verifikasi_dashboard_pin)])
async def web_chat(payload: ChatPayload):
    ensure_db()
    if not payload.pesan.strip():
        raise HTTPException(status_code=400, detail="Pesan tidak boleh kosong.")
    balasan = await asyncio.to_thread(
        jalankan_agent,
        payload.pesan.strip(),
        0,
        "private",
        payload.channel_key or "web_argo",
        "web",
        "owner_argo",
        "Argo",
    )
    return {"balasan": balasan}

@app.post("/api/chat/reset", dependencies=[Depends(verifikasi_dashboard_pin)])
def reset_web_chat(payload: ChatPayload):
    ensure_db()
    return hapus_riwayat_chat(payload.channel_key or "web_argo")

@app.get("/api/file/{arsip_id}", dependencies=[Depends(verifikasi_dashboard_pin)])
def proxy_file_telegram(arsip_id: int):
    """Perantara aman untuk mengunduh/menampilkan file arsip tanpa membocorkan token bot."""
    ensure_db()
    arsip = ambil_arsip_by_id(arsip_id)
    if not arsip:
        raise HTTPException(status_code=404, detail="File arsip tidak ditemukan.")
    try:
        file_bytes = _unduh_file_telegram(arsip["telegram_file_id"])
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

# ================= ENDPOINT BOT DISCORD PUBLIK (FASE 3) =================

@app.get("/setup-discord-commands")
def setup_discord_commands():
    """Buka URL ini sekali di browser untuk mendaftarkan Slash Commands (/tanya, /cuaca, /search, /materi, /profil, /reset_chat)."""
    init_db()
    return daftarkan_slash_commands()

@app.post("/webhook/discord")
async def discord_webhook(request: Request, background_tasks: BackgroundTasks):
    """Menerima Discord HTTP Interactions Endpoint (verifikasi Ed25519 + Deferred Reply agar anti-timeout)."""
    raw_body = await request.body()
    signature = request.headers.get("X-Signature-Ed25519", "")
    timestamp = request.headers.get("X-Signature-Timestamp", "")

    if not verifikasi_signature_discord(raw_body, signature, timestamp):
        raise HTTPException(status_code=401, detail="Invalid Discord request signature")

    payload = json.loads(raw_body.decode("utf-8"))
    interaction_type = payload.get("type")

    # Type 1: PING dari Discord saat verifikasi URL Interactions Endpoint (balas instan)
    if interaction_type == 1:
        return JSONResponse(content={"type": 1})

    # Type 2: APPLICATION_COMMAND
    if interaction_type == 2:
        ensure_db()
        background_tasks.add_task(proses_interaction_background, payload)
        return JSONResponse(content={"type": 5})

    return JSONResponse(content={"type": 1})
