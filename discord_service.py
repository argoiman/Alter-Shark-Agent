import os
import httpx
from dotenv import load_dotenv
from llm import jalankan_agent, bersihkan_teks
from web_search import cek_cuaca, cari_web
from database import cari_pengetahuan, ambil_profil_user, hapus_riwayat_chat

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

def daftarkan_slash_commands() -> dict:
    """Mendaftarkan Slash Commands (/tanya, /cuaca, /search, /materi, /profil, /reset_chat) ke Discord."""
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
    user_id = str(user.get("id", ""))
    channel_id = str(interaction.get("channel_id") or f"dm_{user_id}")
    channel_key = f"dc_ch_{channel_id}"

    owner_id = os.getenv("DISCORD_OWNER_ID", "").strip()
    mode_akses = "private" if (owner_id and user_id == owner_id) else "public"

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
        else:
            jawaban = "Command tidak dikenali."
    except Exception as e:
        jawaban = f"Waduh, lagi ada gangguan teknis pas memproses permintaan lu: {e}"

    teks_final = bersihkan_teks(jawaban)[:1950] or "Selesai diproses."

    followup_url = f"{DISCORD_API}/webhooks/{app_id}/{token}/messages/@original"
    httpx.patch(followup_url, json={"content": teks_final}, timeout=15.0)