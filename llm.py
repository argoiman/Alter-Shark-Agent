import os
import json
import time
from datetime import datetime, timezone, timedelta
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
)
from sheets_service import (
    baca_spreadsheet,
    tambah_baris_spreadsheet,
    update_sel_spreadsheet,
    auto_catat_transaksi_sheet,
)

load_dotenv()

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
        f"Kamu adalah Alter Shark, asisten AI pribadi yang cerdas, ringkas, dan santai.\n"
        f"Waktu saat ini: {sekarang}.\n\n"
        f"MEMORI JANGKA PANJANG PENGGUNA (selalu gunakan sebagai konteks):\n"
        f"{teks_memori}\n\n"
        f"ATURAN KERJA:\n"
        f"1. Gunakan tool keuangan untuk mencatat transaksi atau melihat ringkasan pengeluaran.\n"
        f"2. Gunakan tool tugas untuk mencatat jadwal/deadline, melihat daftar tugas, atau menandai tugas selesai.\n"
        f"3. Jika pengguna menyampaikan fakta penting, target, aturan budget, preferensi, atau memberikan link Google Sheets beserta namanya, "
        f"panggil tool simpan_memori secara otomatis agar kamu mengingatnya di masa depan.\n"
        f"4. Gunakan tool spreadsheet untuk membaca, menambah baris, atau mengedit Google Sheets. Jika pengguna menyebut nama sheet yang link-nya ada di MEMORI JANGKA PANJANG, masukkan link tersebut ke parameter spreadsheet_url."
    )

# Lapis 1: Client Resmi Google Gemini
gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

GEMINI_TOOLS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="tambah_transaksi",
            description="Catat pengeluaran keuangan baru ke database jika pengguna menyebutkan membeli sesuatu atau mengeluarkan uang.",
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
                    "spreadsheet_url": {"type": "STRING", "description": "Link URL atau ID Google Sheets jika pengguna menyebut file tertentu (kosongkan untuk memakai default)"},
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
                        "description": "Daftar nilai kolom dalam satu baris, misal ['2026-12-28', 'Beli buku', '50000']",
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
]

def eksekusi_tool(nama_fungsi: str, argumen: dict) -> dict:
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
    return {"error": f"Fungsi '{nama_fungsi}' tidak dikenal"}

def coba_gemini(pesan_user: str, system_prompt: str) -> str:
    t0 = time.time()
    print("[Router] Menghubungi Gemini (gemini-3.5-flash-lite)...")
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=pesan_user)])]
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[GEMINI_TOOLS],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    for _ in range(4):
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
                hasil = eksekusi_tool(fc.name, argumen)
                response_parts.append(
                    types.Part.from_function_response(name=fc.name, response=hasil)
                )
            contents.append(types.Content(role="user", parts=response_parts))
        else:
            print(f"[Router] Gemini sukses dalam {round(time.time() - t0, 2)}s")
            return response.text or "Berhasil diproses."

    return "Permintaan selesai diproses."

def jalankan_agent(pesan_user: str) -> str:
    system_prompt = bangun_system_prompt()

    # 1. Coba Gemini dulu
    try:
        return coba_gemini(pesan_user, system_prompt)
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

            for _ in range(4):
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
                        hasil = eksekusi_tool(tc.function.name, json.loads(tc.function.arguments))
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(hasil),
                        })
                else:
                    print(f"[Router] {provider['nama']} sukses dalam {round(time.time() - t0, 2)}s")
                    return msg.content or "Berhasil diproses."

            return "Permintaan selesai diproses."
        except Exception as e:
            print(f"[Router] {provider['nama']} gagal ({e}). Lanjut fallback...")

    return "Maaf, semua layanan AI sedang mencapai batas kuota. Coba lagi beberapa saat."