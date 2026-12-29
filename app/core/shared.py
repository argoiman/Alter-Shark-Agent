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

from app.models.database import (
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
from app.core.auth import (
    hash_password,
    verify_password,
    get_current_user,
    require_owner,
    _ekstrak_bearer_token,
)
from app.services.sheets_service import auto_catat_transaksi_sheet
from app.services.llm import jalankan_agent
from app.services.telegram_bot import (
    proses_update_telegram,
    telegram_polling_loop,
    unduh_file_telegram,
    TELEGRAM_API,
)
from app.services.discord_service import (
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


