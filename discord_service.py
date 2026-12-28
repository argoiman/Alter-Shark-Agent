import os
import httpx
from dotenv import load_dotenv
from llm import jalankan_agent, bersihkan_teks
from web_search import cek_cuaca, cari_web
from database import cari_pengetahuan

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
    """Memverifikasi tanda tangan Ed25519 resmi dari Discord tanpa bergantung pada satu library saja."""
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

        print("[Discord Error] Library Ed25519 (cryptography/PyNaCl) tidak tersedia.")
        return False
    except Exception:
        return False

def daftarkan_slash_commands() -> dict:
    """Mendaftarkan 4 Slash Commands publik (/tanya, /cuaca, /search, /materi) ke Discord."""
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
            "description": "Tanya apa saja ke Alter Shark AI (Mode Publik Aman)",
            "options": [
                {
                    "name": "pertanyaan",
                    "description": "Pertanyaan atau topik yang mau lu tanyain",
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
    ]

    res = httpx.put(
        f"{DISCORD_API}/applications/{app_id}/commands",
        headers={"Authorization": f"Bot {bot_token}"},
        json=commands,
        timeout=15.0,
    )
    return {"status_code": res.status_code, "discord_response": res.json()}

def proses_interaction_background(interaction: dict):
    """Menjalankan AI Agent di background dan mengirim hasil ke pesan Discord yang tertunda (Deferred)."""
    app_id = interaction.get("application_id") or os.getenv("DISCORD_APPLICATION_ID", "").strip()
    token = interaction.get("token")
    data = interaction.get("data", {})
    cmd_name = data.get("name", "")
    options = {opt["name"]: opt["value"] for opt in data.get("options", [])}

    member = interaction.get("member") or {}
    user = member.get("user") or interaction.get("user") or {}
    username = user.get("username", "User")
    user_id = str(user.get("id", ""))

    owner_id = os.getenv("DISCORD_OWNER_ID", "").strip()
    mode_akses = "private" if (owner_id and user_id == owner_id) else "public"

    try:
        if cmd_name == "tanya":
            pertanyaan = options.get("pertanyaan", "")
            jawaban = jalankan_agent(
                f"[User Discord: {username}] {pertanyaan}",
                mode=mode_akses,
            )
        elif cmd_name == "cuaca":
            lokasi = options.get("lokasi", "Jakarta")
            data_cuaca = cek_cuaca(lokasi)
            jawaban = jalankan_agent(
                f"Rangkum data cuaca ini dengan bahasa santai gw/lu tanpa markdown tebal: {data_cuaca}",
                mode="public",
            )
        elif cmd_name == "search":
            query = options.get("query", "")
            hasil_web = cari_web(query)
            jawaban = jalankan_agent(
                f"Rangkum hasil pencarian internet untuk '{query}' ini dengan bahasa santai gw/lu tanpa markdown tebal: {hasil_web}",
                mode="public",
            )
        elif cmd_name == "materi":
            topik = options.get("topik", "")
            hasil_materi = cari_pengetahuan(topik)
            jawaban = jalankan_agent(
                f"User Discord '{username}' mencari materi tentang '{topik}'. Jelaskan berdasarkan hasil Knowledge Base berikut (jika kosong, bantu jelaskan secara umum): {hasil_materi}",
                mode="public",
            )
        else:
            jawaban = "Command tidak dikenali."
    except Exception as e:
        jawaban = f"Waduh, lagi ada gangguan teknis pas memproses permintaan lu: {e}"

    teks_final = bersihkan_teks(jawaban)[:1950] or "Selesai diproses."

    followup_url = f"{DISCORD_API}/webhooks/{app_id}/{token}/messages/@original"
    httpx.patch(followup_url, json={"content": teks_final}, timeout=15.0)