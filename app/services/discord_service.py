import os
import httpx
from dotenv import load_dotenv
from app.services.llm import jalankan_agent, bersihkan_teks
from app.services.web_search import cek_cuaca, cari_web
from app.models.database import (
    cari_pengetahuan,
    ambil_profil_user,
    hapus_riwayat_chat,
    buat_tiket_otp_discord,
)

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
except ImportError:
    Ed25519PublicKey = None

try:
    from nacl.signing import VerifyKey
except ImportError:
    VerifyKey = None

load_dotenv()

DISCORD_API = "https://discord.com/api/v10"


def verifikasi_signature_discord(raw_body: bytes, signature: str, timestamp: str) -> bool:
    """Memverifikasi tanda tangan Ed25519 resmi dari Discord."""
    public_key = os.getenv("DISCORD_PUBLIC_KEY", "").strip()
    if not public_key or not signature or not timestamp:
        return False

    pesan = timestamp.encode("utf-8") + raw_body
    try:
        sig_bytes = bytes.fromhex(signature)
        key_bytes = bytes.fromhex(public_key)

        if Ed25519PublicKey is not None:
            Ed25519PublicKey.from_public_bytes(key_bytes).verify(sig_bytes, pesan)
            return True

        if VerifyKey is not None:
            VerifyKey(key_bytes).verify(pesan, sig_bytes)
            return True

        print("[Discord Error] Library Ed25519 tidak tersedia.")
        return False
    except Exception:
        return False


def _ambil_nama_guild(guild_id: str) -> str:
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not guild_id or not bot_token:
        return ""
    try:
        res = httpx.get(
            f"{DISCORD_API}/guilds/{guild_id}",
            headers={"Authorization": f"Bot {bot_token}"},
            timeout=8.0,
        )
        if res.status_code == 200:
            return res.json().get("name", "")
    except Exception:
        pass
    return ""


def pasang_panel_otp_di_guild(guild_id: str) -> dict:
    """Membuat/menemukan channel #alter-shark-otp di server Discord dan mengirim tombol Ephemeral OTP."""
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not bot_token:
        return {"status": "gagal", "pesan": "DISCORD_BOT_TOKEN belum diset di Environment Variables."}
    if not guild_id:
        return {"status": "gagal", "pesan": "guild_id wajib diisi."}

    headers = {"Authorization": f"Bot {bot_token}", "Content-Type": "application/json"}

    ch_res = httpx.get(f"{DISCORD_API}/guilds/{guild_id}/channels", headers=headers, timeout=15.0)
    if ch_res.status_code != 200:
        return {"status": "gagal", "pesan": f"Gagal membaca daftar channel guild: {ch_res.text}"}

    channels = ch_res.json()
    target_channel = next((c for c in channels if c.get("name") == "alter-shark-otp" and c.get("type") == 0), None)

    if not target_channel:
        create_res = httpx.post(
            f"{DISCORD_API}/guilds/{guild_id}/channels",
            headers=headers,
            json={
                "name": "alter-shark-otp",
                "type": 0,
                "topic": "Klik tombol di bawah untuk mendapatkan kode OTP login Web Command Center Alter Shark (Ephemeral).",
            },
            timeout=15.0,
        )
        if create_res.status_code not in (200, 201):
            return {"status": "gagal", "pesan": f"Gagal membuat channel #alter-shark-otp: {create_res.text}"}
        target_channel = create_res.json()

    channel_id = target_channel["id"]
    payload_pesan = {
        "embeds": [
            {
                "title": "Alter Shark Web Command Center — Verifikasi OTP",
                "description": (
                    "Klik tombol **Ambil Kode OTP Login** di bawah ini untuk mendapatkan kode OTP 6 digit.\n\n"
                    "- Kode hanya muncul di layar lu sendiri (*Only you can see this*).\n"
                    "- Berlaku selama **10 menit** untuk 1 kali login atau penautan akun Web."
                ),
                "color": 3447003,
            }
        ],
        "components": [
            {
                "type": 1,
                "components": [
                    {
                        "type": 2,
                        "style": 1,
                        "label": "Ambil Kode OTP Login",
                        "custom_id": "ambil_otp_login",
                    }
                ],
            }
        ],
    }

    msg_res = httpx.post(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers=headers,
        json=payload_pesan,
        timeout=15.0,
    )
    if msg_res.status_code not in (200, 201):
        return {"status": "gagal", "pesan": f"Gagal mengirim panel OTP: {msg_res.text}"}

    return {
        "status": "berhasil",
        "channel_id": channel_id,
        "channel_name": "alter-shark-otp",
        "pesan": "Panel tombol OTP berhasil dipasang di #alter-shark-otp.",
    }


def proses_tombol_otp_ephemeral(interaction: dict) -> dict:
    """Membuat tiket OTP dari klik tombol Discord & mengembalikan payload Ephemeral (flags=64) instan."""
    member = interaction.get("member") or {}
    user = member.get("user") or interaction.get("user") or {}
    dc_user_id = str(user.get("id", "")).strip()
    dc_username = user.get("username") or user.get("global_name") or "User"
    guild_id = str(interaction.get("guild_id") or "").strip()
    guild_name = _ambil_nama_guild(guild_id)

    if not dc_user_id:
        return {
            "type": 4,
            "data": {
                "flags": 64,
                "content": "Gagal membaca akun Discord lu. Coba klik tombolnya lagi.",
            },
        }

    ticket = buat_tiket_otp_discord(
        discord_user_id=dc_user_id,
        discord_username=dc_username,
        guild_id=guild_id,
        guild_name=guild_name,
        ttl_menit=10,
    )

    return {
        "type": 4,
        "data": {
            "flags": 64,
            "content": (
                f"Kode OTP Login Alter Shark lu ({dc_username}): **{ticket['code']}**\n"
                f"Berlaku selama 10 menit dan hanya bisa dipakai 1 kali.\n"
                f"Masukkan kode ini di halaman Web Command Center (tab Login Discord OTP atau Bind Discord)."
            ),
        },
    }


def daftarkan_slash_commands() -> dict:
    """Mendaftarkan Slash Commands (/tanya, /cuaca, /search, /materi, /profil, /reset_chat, /setup_otp) ke Discord."""
    app_id = os.getenv("DISCORD_APPLICATION_ID", "").strip()
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()

    if not app_id or not bot_token:
        return {
            "status": "gagal",
            "pesan": "DISCORD_APPLICATION_ID atau DISCORD_BOT_TOKEN belum diisi di Environment Variables Vercel.",
        }

    commands = [
        {
            "name": "tanya",
            "description": "Ngobrol atau tanya apa saja ke Alter Shark AI (nyambung konteks channel & personal)",
            "options": [
                {
                    "name": "pertanyaan",
                    "description": "Pesan atau pertanyaan lu",
                    "type": 3,
                    "required": True,
                }
            ],
        },
        {
            "name": "cuaca",
            "description": "Cek cuaca real-time & prakiraan hujan di suatu kota/wilayah",
            "options": [
                {
                    "name": "lokasi",
                    "description": "Nama kota atau kecamatan, misal: Bekasi atau Jakarta Timur",
                    "type": 3,
                    "required": True,
                }
            ],
        },
        {
            "name": "search",
            "description": "Cari berita terkini atau informasi di internet",
            "options": [
                {
                    "name": "query",
                    "description": "Kata kunci pencarian",
                    "type": 3,
                    "required": True,
                }
            ],
        },
        {
            "name": "materi",
            "description": "Cari catatan atau materi kuliah tersimpan di Knowledge Base",
            "options": [
                {
                    "name": "topik",
                    "description": "Kata kunci materi yang dicari",
                    "type": 3,
                    "required": True,
                }
            ],
        },
        {
            "name": "profil",
            "description": "Lihat hal-hal personal yang Alter Shark inget tentang akun lu",
        },
        {
            "name": "reset_chat",
            "description": "Hapus riwayat konteks obrolan grup di channel ini untuk mulai topik baru",
        },
        {
            "name": "setup_otp",
            "description": "(Khusus Owner) Buat channel #alter-shark-otp dan kirim panel tombol OTP login web",
        },
    ]

    res = httpx.put(
        f"{DISCORD_API}/applications/{app_id}/commands",
        headers={"Authorization": f"Bot {bot_token}"},
        json=commands,
        timeout=15.0,
    )
    return {"status_code": res.status_code, "discord_response": res.json()}


def proses_interaction_background(interaction: dict):
    """Menjalankan AI Agent dengan konteks channel bersama + personalisasi per user Discord."""
    app_id = interaction.get("application_id") or os.getenv("DISCORD_APPLICATION_ID", "").strip()
    token = interaction.get("token")
    data = interaction.get("data", {})
    cmd_name = data.get("name", "")
    options = {opt["name"]: opt["value"] for opt in data.get("options", [])}

    member = interaction.get("member") or {}
    user = member.get("user") or interaction.get("user") or {}
    username = member.get("nick") or user.get("global_name") or user.get("username") or "User"
    raw_username = (user.get("username") or "").strip().lower()
    user_id = str(user.get("id", ""))
    guild_id = str(interaction.get("guild_id") or "")
    channel_id = str(interaction.get("channel_id") or f"dm_{user_id}")
    channel_key = f"dc_ch_{channel_id}"

    owner_id = os.getenv("DISCORD_OWNER_ID", "").strip()
    owner_user = os.getenv("OWNER_DISCORD_USERNAME", "xunozu").strip().lower()
    is_owner = (owner_id and user_id == owner_id) or (owner_user and raw_username == owner_user)
    mode_akses = "private" if is_owner else "public"

    try:
        if cmd_name == "tanya":
            pertanyaan = options.get("pertanyaan", "")
            jawaban = jalankan_agent(
                pertanyaan,
                mode=mode_akses,
                channel_key=channel_key,
                platform="discord",
                user_id=user_id,
                username=username,
            )
        elif cmd_name == "cuaca":
            lokasi = options.get("lokasi", "Jakarta")
            data_cuaca = cek_cuaca(lokasi)
            jawaban = jalankan_agent(
                f"Cek cuaca di {lokasi}. Data real-time: {data_cuaca}",
                mode="public",
                channel_key=channel_key,
                platform="discord",
                user_id=user_id,
                username=username,
            )
        elif cmd_name == "search":
            query = options.get("query", "")
            hasil_web = cari_web(query)
            jawaban = jalankan_agent(
                f"Cari info tentang '{query}'. Hasil web: {hasil_web}",
                mode="public",
                channel_key=channel_key,
                platform="discord",
                user_id=user_id,
                username=username,
            )
        elif cmd_name == "materi":
            topik = options.get("topik", "")
            hasil_materi = cari_pengetahuan(topik)
            jawaban = jalankan_agent(
                f"Cari materi kuliah/catatan tentang '{topik}'. Hasil Knowledge Base: {hasil_materi}",
                mode="public",
                channel_key=channel_key,
                platform="discord",
                user_id=user_id,
                username=username,
            )
        elif cmd_name == "profil":
            profil = ambil_profil_user("discord", user_id)
            if not profil:
                jawaban = f"Gw belum nyimpen catatan personal khusus buat lu ({username}). Ceritain aja hobi, jurusan, atau preferensi lu pas /tanya, nanti otomatis gw inget!"
            else:
                daftar = "\n".join([f"- ({p['kategori']}) {p['fakta']}" for p in profil])
                jawaban = f"Ini hal-hal yang gw inget khusus tentang lu ({username}):\n{daftar}"
        elif cmd_name == "reset_chat":
            hapus_riwayat_chat(channel_key)
            jawaban = "Sip, memori obrolan di channel ini udah gw bersihin. Profil personal tiap orang tetap aman."
        elif cmd_name == "setup_otp":
            if not is_owner:
                jawaban = "Perintah ini khusus Owner."
            elif not guild_id:
                jawaban = "Jalankan /setup_otp di dalam server Discord tujuan, bukan di DM."
            else:
                res_otp = pasang_panel_otp_di_guild(guild_id)
                jawaban = res_otp.get("pesan", "Selesai.")
        else:
            jawaban = "Command tidak dikenali."
    except Exception as e:
        jawaban = f"Waduh, lagi ada gangguan teknis pas memproses permintaan lu: {e}"

    teks_final = bersihkan_teks(jawaban)[:1950] or "Selesai diproses."

    followup_url = f"{DISCORD_API}/webhooks/{app_id}/{token}/messages/@original"
    httpx.patch(followup_url, json={"content": teks_final}, timeout=15.0)


_proses_asli = proses_interaction_background

def proses_interaction_background(interaction: dict):
    from app.models.database import init_db
    init_db()
    return _proses_asli(interaction)
