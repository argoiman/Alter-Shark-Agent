import os
import re
import json
import time
import base64
from datetime import datetime, timezone, timedelta
import httpx
from google import genai
from google.genai import types
from openai import OpenAI
from dotenv import load_dotenv
from database import (
    tambah_transaksi,
    cek_ringkasan_keuangan,
    tambah_tugas,
    daftar_tugas,
    selesaikan_tugas,
    simpan_memori,
    ambil_semua_memori,
    hapus_memori,
    cari_arsip_file,
    ambil_arsip_by_id,
)
from sheets_service import (
    baca_spreadsheet,
    tambah_baris_spreadsheet,
    update_sel_spreadsheet,
    auto_catat_transaksi_sheet,
)
from web_search import cari_web

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

def bersihkan_teks(teks: str) -> str:
    """Menghapus formatting markdown berantakan (**bold**, ### heading) agar bersih di Telegram."""
    if not teks:
        return ""
    teks = re.sub(r"\*\*(.*?)\*\*", r"\1", teks)
    teks = re.sub(r"__(.*?)__", r"\1", teks)
    teks = re.sub(r"^#{1,6}\s*", "", teks, flags=re.MULTILINE)
    return teks.strip()

def bangun_system_prompt() -> str:
    """Menyusun instruksi sistem lengkap dengan waktu WIB saat ini dan Memori Jangka Panjang dari Neon."""
    wib = timezone(timedelta(hours=7))
    sekarang = datetime.now(wib).strftime("%A, %d %B %Y pukul %H:%M WIB")

    try:
        daftar_memori = ambil_semua_memori()
    except Exception:
        daftar_memori = []

    if daftar_memori:
        teks_memori = "\n".join(
            [f"- [ID:{m['id']}] ({m['kategori']}) {m['isi']}" for m in daftar_memori]
        )
    else:
        teks_memori = "- Belum ada memori tersimpan."

    return (
        f"Lu adalah Alter Shark, asisten AI pribadi yang cerdas, to the point, dan asik diajak ngobrol.\n"
        f"Waktu saat ini: {sekarang}.\n\n"
        f"ATURAN GAYA BAHASA & FORMAT (WAJIB DIPATUHI):\n"
        f"- Selalu pakai kata ganti 'gw' dan 'lu' secara konsisten. DILARANG KERAS memakai kata 'saya', 'aku', 'kamu', atau 'Anda'.\n"
        f"- JANGAN PERNAH memakai format markdown seperti **teks tebal**, *miring*, atau ### heading. Tulis teks biasa yang bersih dan rapi.\n"
        f"- Kalau bikin daftar/list, cukup pakai tanda strip (-) atau angka (1., 2., 3.) tanpa tanda bintang.\n\n"
        f"MEMORI JANGKA PANJANG PENGGUNA (selalu gunakan sebagai konteks):\n"
        f"{teks_memori}\n\n"
        f"ATURAN KERJA:\n"
        f"1. Gunakan tool keuangan untuk mencatat transaksi atau melihat ringkasan pengeluaran.\n"
        f"2. Gunakan tool tugas untuk mencatat jadwal/deadline, melihat daftar tugas, atau menandai tugas selesai.\n"
        f"3. Kalau user ngasih fakta penting, target, aturan budget, preferensi, atau link Google Sheets beserta namanya, "
        f"panggil tool simpan_memori otomatis biar lu inget seterusnya.\n"
        f"4. Gunakan tool spreadsheet untuk membaca, menambah baris, atau mengedit Google Sheets. Kalau user nyebut nama sheet yang link-nya ada di MEMORI JANGKA PANJANG, masukkan link itu ke parameter spreadsheet_url.\n"
        f"5. Gunakan tool cari_web kalau user nanya berita terkini, cuaca, fakta terbaru, atau minta nyari info di internet.\n"
        f"6. Gunakan tool cari_arsip_file dan kirim_ulang_file kalau user nyari atau minta dikirim ulang foto/dokumen yang pernah di-upload ke Telegram Vault."
    )

# Lapis 1: Client Resmi Google Gemini
gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

GEMINI_TOOLS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="tambah_transaksi",
            description="Catat pengeluaran keuangan baru ke database jika pengguna menyebutkan membeli sesuatu, mengeluarkan uang, atau dari foto struk belanja.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "keterangan": {"type": "STRING", "description": "Nama barang atau keperluan pengeluaran"},
                    "nominal": {"type": "INTEGER", "description": "Jumlah uang dalam Rupiah penuh tanpa titik/koma"},
                    "kategori": {"type": "STRING", "description": "Kategori: Makanan, Minuman, Transportasi, Kuliah, Hiburan, atau Lainnya"},
                },
                "required": ["keterangan", "nominal", "kategori"],
            },
        ),
        types.FunctionDeclaration(
            name="cek_ringkasan_keuangan",
            description="Melihat total seluruh pengeluaran dan 5 riwayat transaksi terbaru.",
            parameters={"type": "OBJECT", "properties": {}},
        ),
        types.FunctionDeclaration(
            name="tambah_tugas",
            description="Mencatat tugas baru, jadwal, atau deadline ke database.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "judul": {"type": "STRING", "description": "Judul tugas atau agenda"},
                    "deadline": {"type": "STRING", "description": "Waktu/tanggal tenggat, misal 'Besok 09:00' atau '2026-12-30'"},
                    "deskripsi": {"type": "STRING", "description": "Catatan tambahan tugas (opsional)"},
                },
                "required": ["judul"],
            },
        ),
        types.FunctionDeclaration(
            name="daftar_tugas",
            description="Melihat daftar tugas berdasarkan status ('pending', 'selesai', atau 'semua').",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "status": {"type": "STRING", "description": "Filter status: 'pending', 'selesai', atau 'semua'"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="selesaikan_tugas",
            description="Menandai tugas sudah selesai berdasarkan ID tugas.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "tugas_id": {"type": "INTEGER", "description": "ID angka tugas yang diselesaikan"},
                },
                "required": ["tugas_id"],
            },
        ),
        types.FunctionDeclaration(
            name="simpan_memori",
            description="Menyimpan fakta penting jangka panjang, target, batas budget, link spreadsheet, atau preferensi pengguna.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "kategori": {"type": "STRING", "description": "Kategori memori: Budget, Preferensi, Target, Spreadsheet, Akademik, atau Pribadi"},
                    "isi": {"type": "STRING", "description": "Isi fakta yang perlu diingat jangka panjang"},
                },
                "required": ["kategori", "isi"],
            },
        ),
        types.FunctionDeclaration(
            name="hapus_memori",
            description="Menghapus memori jangka panjang yang sudah tidak relevan berdasarkan ID-nya.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "memori_id": {"type": "INTEGER", "description": "ID memori yang akan dihapus"},
                },
                "required": ["memori_id"],
            },
        ),
        types.FunctionDeclaration(
            name="baca_spreadsheet",
            description="Membaca isi baris data dari Google Sheets milik pengguna.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "nama_sheet": {"type": "STRING", "description": "Nama tab worksheet, default 'Sheet1'"},
                    "limit": {"type": "INTEGER", "description": "Jumlah maksimal baris yang dibaca"},
                    "spreadsheet_url": {"type": "STRING", "description": "Link URL atau ID Google Sheets tertentu (opsional)"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="tambah_baris_spreadsheet",
            description="Menambahkan satu baris data baru ke bagian bawah tab Google Sheets.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "data_baris": {
                        "type": "ARRAY",
                        "items": {"type": "STRING"},
                        "description": "Daftar nilai kolom dalam satu baris",
                    },
                    "nama_sheet": {"type": "STRING", "description": "Nama tab worksheet tujuan, default 'Sheet1'"},
                    "spreadsheet_url": {"type": "STRING", "description": "Link URL atau ID Google Sheets tertentu (opsional)"},
                },
                "required": ["data_baris"],
            },
        ),
        types.FunctionDeclaration(
            name="update_sel_spreadsheet",
            description="Mengubah nilai satu sel tertentu (misal 'B2') di Google Sheets.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "sel": {"type": "STRING", "description": "Koordinat sel seperti 'A1' atau 'C5'"},
                    "nilai": {"type": "STRING", "description": "Nilai teks atau angka baru"},
                    "nama_sheet": {"type": "STRING", "description": "Nama tab worksheet, default 'Sheet1'"},
                    "spreadsheet_url": {"type": "STRING", "description": "Link URL atau ID Google Sheets tertentu (opsional)"},
                },
                "required": ["sel", "nilai"],
            },
        ),
        types.FunctionDeclaration(
            name="cari_web",
            description="Mencari informasi terbaru, cuaca, berita, atau fakta umum di internet.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "query": {"type": "STRING", "description": "Kata kunci pencarian web"},
                    "max_results": {"type": "INTEGER", "description": "Jumlah maksimal hasil (default 5)"},
                },
                "required": ["query"],
            },
        ),
        types.FunctionDeclaration(
            name="cari_arsip_file",
            description="Mencari daftar foto struk atau dokumen yang pernah diunggah ke Telegram Vault.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "kata_kunci": {"type": "STRING", "description": "Nama file atau kata kunci keterangan (kosongkan untuk melihat 20 file terbaru)"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="kirim_ulang_file",
            description="Mengirimkan kembali foto atau dokumen yang tersimpan di arsip ke chat Telegram pengguna berdasarkan ID arsip.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "arsip_id": {"type": "INTEGER", "description": "ID angka file di tabel arsip_file"},
                },
                "required": ["arsip_id"],
            },
        ),
    ]
)

# Lapis 2 & 3: Fallback (Groq & OpenRouter)
FALLBACK_PROVIDERS = [
    {
        "nama": "Groq (Qwen 3.8)",
        "client": OpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=os.getenv("GROQ_API_KEY"),
        ),
        "model": "qwen/qwen3.8-27b",
    },
    {
        "nama": "OpenRouter (NVIDIA Nemotron)",
        "client": OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.getenv("OPENROUTER_API_KEY"),
        ),
        "model": "nvidia/nemotron-3.5-super-vl:free",
    },
]

OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "tambah_transaksi",
            "description": "Catat pengeluaran keuangan baru ke database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keterangan": {"type": "string"},
                    "nominal": {"type": "integer"},
                    "kategori": {"type": "string"},
                },
                "required": ["keterangan", "nominal", "kategori"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cek_ringkasan_keuangan",
            "description": "Melihat total pengeluaran dan 5 riwayat transaksi terbaru.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tambah_tugas",
            "description": "Mencatat tugas baru, jadwal, atau deadline ke database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "judul": {"type": "string"},
                    "deadline": {"type": "string"},
                    "deskripsi": {"type": "string"},
                },
                "required": ["judul"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "daftar_tugas",
            "description": "Melihat daftar tugas berdasarkan status ('pending', 'selesai', atau 'semua').",
            "parameters": {
                "type": "object",
                "properties": {"status": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "selesaikan_tugas",
            "description": "Menandai tugas sudah selesai berdasarkan ID tugas.",
            "parameters": {
                "type": "object",
                "properties": {"tugas_id": {"type": "integer"}},
                "required": ["tugas_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "simpan_memori",
            "description": "Menyimpan fakta penting jangka panjang, target, link spreadsheet, atau preferensi pengguna.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kategori": {"type": "string"},
                    "isi": {"type": "string"},
                },
                "required": ["kategori", "isi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "hapus_memori",
            "description": "Menghapus memori jangka panjang berdasarkan ID.",
            "parameters": {
                "type": "object",
                "properties": {"memori_id": {"type": "integer"}},
                "required": ["memori_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "baca_spreadsheet",
            "description": "Membaca isi baris data dari Google Sheets milik pengguna.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nama_sheet": {"type": "string"},
                    "limit": {"type": "integer"},
                    "spreadsheet_url": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tambah_baris_spreadsheet",
            "description": "Menambahkan satu baris data baru ke tab Google Sheets.",
            "parameters": {
                "type": "object",
                "properties": {
                    "data_baris": {"type": "array", "items": {"type": "string"}},
                    "nama_sheet": {"type": "string"},
                    "spreadsheet_url": {"type": "string"},
                },
                "required": ["data_baris"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_sel_spreadsheet",
            "description": "Mengubah nilai satu sel tertentu di Google Sheets.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sel": {"type": "string"},
                    "nilai": {"type": "string"},
                    "nama_sheet": {"type": "string"},
                    "spreadsheet_url": {"type": "string"},
                },
                "required": ["sel", "nilai"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cari_web",
            "description": "Mencari informasi terbaru, cuaca, berita, atau fakta umum di internet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cari_arsip_file",
            "description": "Mencari daftar foto atau dokumen yang pernah diunggah ke Telegram Vault.",
            "parameters": {
                "type": "object",
                "properties": {"kata_kunci": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kirim_ulang_file",
            "description": "Mengirimkan kembali foto atau dokumen yang tersimpan di arsip ke chat Telegram pengguna.",
            "parameters": {
                "type": "object",
                "properties": {"arsip_id": {"type": "integer"}},
                "required": ["arsip_id"],
            },
        },
    },
]

def _kirim_file_ke_telegram(arsip_id: int, chat_id: int) -> dict:
    if not chat_id:
        return {"status": "gagal", "pesan": "Chat ID tujuan tidak tersedia."}
    arsip = ambil_arsip_by_id(arsip_id)
    if not arsip:
        return {"status": "gagal", "pesan": f"File arsip dengan ID {arsip_id} tidak ditemukan."}

    file_id = arsip["telegram_file_id"]
    caption = f"[Arsip #{arsip['id']}] {arsip['nama_file']}\n{arsip['keterangan']}".strip()
    tipe = arsip["tipe_file"]

    endpoint_map = {
        "foto": ("sendPhoto", "photo"),
        "audio": ("sendAudio", "audio"),
        "voice": ("sendVoice", "voice"),
        "video": ("sendVideo", "video"),
    }
    endpoint, field_name = endpoint_map.get(tipe, ("sendDocument", "document"))

    res = httpx.post(
        f"{TELEGRAM_API}/{endpoint}",
        json={"chat_id": chat_id, field_name: file_id, "caption": caption[:1000]},
        timeout=15.0,
    )

    if res.status_code == 200 and res.json().get("ok"):
        return {"status": "berhasil", "nama_file": arsip["nama_file"]}
    return {"status": "gagal", "pesan": f"Telegram menolak pengiriman ulang: {res.text}"}

def eksekusi_tool(nama_fungsi: str, argumen: dict, chat_id: int = 0) -> dict:
    print(f"[Agent Action] Menjalankan {nama_fungsi} -> {argumen}")
    if nama_fungsi == "tambah_transaksi":
        hasil = tambah_transaksi(**argumen)
        auto_catat_transaksi_sheet(**argumen)
        return hasil
    elif nama_fungsi == "cek_ringkasan_keuangan":
        return cek_ringkasan_keuangan()
    elif nama_fungsi == "tambah_tugas":
        return tambah_tugas(**argumen)
    elif nama_fungsi == "daftar_tugas":
        return daftar_tugas(**argumen)
    elif nama_fungsi == "selesaikan_tugas":
        return selesaikan_tugas(**argumen)
    elif nama_fungsi == "simpan_memori":
        return simpan_memori(**argumen)
    elif nama_fungsi == "hapus_memori":
        return hapus_memori(**argumen)
    elif nama_fungsi == "baca_spreadsheet":
        return baca_spreadsheet(**argumen)
    elif nama_fungsi == "tambah_baris_spreadsheet":
        return tambah_baris_spreadsheet(**argumen)
    elif nama_fungsi == "update_sel_spreadsheet":
        return update_sel_spreadsheet(**argumen)
    elif nama_fungsi == "cari_web":
        return cari_web(**argumen)
    elif nama_fungsi == "cari_arsip_file":
        return cari_arsip_file(**argumen)
    elif nama_fungsi == "kirim_ulang_file":
        return _kirim_file_ke_telegram(arsip_id=argumen["arsip_id"], chat_id=chat_id)
    return {"error": f"Fungsi '{nama_fungsi}' tidak dikenal"}

def coba_gemini(pesan_user: str, system_prompt: str, chat_id: int = 0) -> str:
    t0 = time.time()
    print("[Router] Menghubungi Gemini (gemini-3.5-flash-lite)...")
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=pesan_user)])]
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[GEMINI_TOOLS],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    for _ in range(5):
        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=config,
        )

        if response.function_calls:
            contents.append(response.candidates[0].content)
            response_parts = []
            for fc in response.function_calls:
                argumen = dict(fc.args) if fc.args else {}
                hasil = eksekusi_tool(fc.name, argumen, chat_id=chat_id)
                response_parts.append(
                    types.Part.from_function_response(name=fc.name, response=hasil)
                )
            contents.append(types.Content(role="user", parts=response_parts))
        else:
            print(f"[Router] Gemini sukses dalam {round(time.time() - t0, 2)}s")
            return bersihkan_teks(response.text) or "Berhasil diproses."

    return "Permintaan selesai diproses."

def jalankan_agent(pesan_user: str, chat_id: int = 0) -> str:
    system_prompt = bangun_system_prompt()

    # 1. Coba Gemini dulu
    try:
        return coba_gemini(pesan_user, system_prompt, chat_id=chat_id)
    except Exception as e:
        print(f"[Router] Gemini gagal ({e}). Lanjut fallback...")

    # 2. Lanjut ke Groq lalu OpenRouter
    for provider in FALLBACK_PROVIDERS:
        t0 = time.time()
        try:
            print(f"[Router] Menghubungi {provider['nama']}...")
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": pesan_user},
            ]

            for _ in range(5):
                res = provider["client"].chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    tools=OPENAI_TOOLS,
                    tool_choice="auto",
                )
                msg = res.choices[0].message

                if msg.tool_calls:
                    messages.append({
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                            }
                            for tc in msg.tool_calls
                        ],
                    })
                    for tc in msg.tool_calls:
                        hasil = eksekusi_tool(
                            tc.function.name,
                            json.loads(tc.function.arguments),
                            chat_id=chat_id,
                        )
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(hasil),
                        })
                else:
                    print(f"[Router] {provider['nama']} sukses dalam {round(time.time() - t0, 2)}s")
                    return bersihkan_teks(msg.content) or "Berhasil diproses."

            return "Permintaan selesai diproses."
        except Exception as e:
            print(f"[Router] {provider['nama']} gagal ({e}). Lanjut fallback...")

    return "Maaf bro, semua layanan AI lagi limit kuota. Coba lagi bentar ya."

def jalankan_agent_gambar(pesan_user: str, image_bytes: bytes, mime_type: str = "image/jpeg", chat_id: int = 0) -> str:
    """Memproses foto struk atau gambar memakai Gemini Vision (fallback NVIDIA Nemotron VL)."""
    system_prompt = bangun_system_prompt()
    instruksi = (
        f"{pesan_user}\n\n"
        "Instruksi tambahan untuk gambar: Periksa gambar ini dengan teliti. "
        "Jika gambar ini adalah struk belanja, nota, atau bukti transfer/pembayaran, ekstrak item dan nominalnya lalu panggil tool tambah_transaksi. "
        "Jika bukan struk, jelaskan isi gambar ini secara ringkas dan jelas tanpa memakai format **teks**."
    )

    # 1. Coba Gemini Vision dulu
    try:
        print("[Router Vision] Menghubungi Gemini Vision...")
        contents = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    types.Part.from_text(text=instruksi),
                ],
            )
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[GEMINI_TOOLS],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

        for _ in range(5):
            response = gemini_client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=contents,
                config=config,
            )
            if response.function_calls:
                contents.append(response.candidates[0].content)
                response_parts = []
                for fc in response.function_calls:
                    argumen = dict(fc.args) if fc.args else {}
                    hasil = eksekusi_tool(fc.name, argumen, chat_id=chat_id)
                    response_parts.append(
                        types.Part.from_function_response(name=fc.name, response=hasil)
                    )
                contents.append(types.Content(role="user", parts=response_parts))
            else:
                return bersihkan_teks(response.text) or "Gambar berhasil diproses."
    except Exception as e:
        print(f"[Router Vision] Gemini gagal ({e}). Lanjut fallback OpenRouter VL...")

    # 2. Fallback ke OpenRouter NVIDIA Nemotron VL
    try:
        b64 = base64.b64encode(image_bytes).decode("utf-8")
        or_provider = FALLBACK_PROVIDERS[1]
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": instruksi},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                ],
            },
        ]
        res = or_provider["client"].chat.completions.create(
            model=or_provider["model"],
            messages=messages,
            tools=OPENAI_TOOLS,
            tool_choice="auto",
        )
        msg = res.choices[0].message
        if msg.tool_calls:
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ],
            })
            for tc in msg.tool_calls:
                hasil = eksekusi_tool(tc.function.name, json.loads(tc.function.arguments), chat_id=chat_id)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(hasil),
                })
            final_res = or_provider["client"].chat.completions.create(
                model=or_provider["model"],
                messages=messages,
            )
            return bersihkan_teks(final_res.choices[0].message.content)
        return bersihkan_teks(msg.content) or "Gambar berhasil diproses."
    except Exception as e:
        return f"File udah aman di Vault, tapi analisis gambar lagi gagal sementara: {e}"