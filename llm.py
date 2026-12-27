import os
import json
from openai import OpenAI
from dotenv import load_dotenv
from database import tambah_transaksi, cek_ringkasan_keuangan

load_dotenv()

# Konfigurasi 3 Provider AI Gratis (Utama + 2 Fallback)
PROVIDERS = [
    {
        "nama": "Gemini",
        "client": OpenAI(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key=os.getenv("GEMINI_API_KEY"),
        ),
        "model": "gemini-2.5-flash",
    },
    {
        "nama": "Groq",
        "client": OpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=os.getenv("GROQ_API_KEY"),
        ),
        "model": "llama-3.3-70b-versatile",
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

# Daftar Tools (Tangan AI untuk mengubah/membaca database Neon)
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "tambah_transaksi",
            "description": "Catat pengeluaran keuangan baru ke database jika pengguna menyebutkan membeli sesuatu atau mengeluarkan uang.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keterangan": {
                        "type": "string",
                        "description": "Nama barang atau keperluan pengeluaran, misal: 'Kopi susu' atau 'Makan siang'",
                    },
                    "nominal": {
                        "type": "integer",
                        "description": "Jumlah uang dalam Rupiah penuh tanpa titik/koma, misal: 18000",
                    },
                    "kategori": {
                        "type": "string",
                        "description": "Kategori pengeluaran: Makanan, Minuman, Transportasi, Kuliah, Hiburan, atau Lainnya",
                    },
                },
                "required": ["keterangan", "nominal", "kategori"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cek_ringkasan_keuangan",
            "description": "Melihat total seluruh pengeluaran dan 5 riwayat transaksi terbaru dari database.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

def panggil_llm(messages: list, pakai_tools: bool = True):
    """Mencoba Gemini dulu, lalu otomatis pindah ke Groq / OpenRouter jika limit atau gagal."""
    for provider in PROVIDERS:
        try:
            print(f"[Router] Menghubungi {provider['nama']}...")
            kwargs = {
                "model": provider["model"],
                "messages": messages,
            }
            if pakai_tools:
                kwargs["tools"] = TOOLS
                kwargs["tool_choice"] = "auto"

            response = provider["client"].chat.completions.create(**kwargs)
            return response.choices[0].message
        except Exception as e:
            print(f"[Router] {provider['nama']} gagal ({e}). Lanjut fallback...")
    return None

def jalankan_agent(pesan_user: str) -> str:
    """Siklus AI Agent: Mikir -> Panggil Tool Database -> Rangkum Jawaban."""
    messages = [
        {
            "role": "system",
            "content": (
                "Kamu adalah Alter Shark, asisten AI pribadi yang cerdas, ringkas, dan santai. "
                "Gunakan tool yang tersedia untuk mencatat transaksi ke database atau mengecek ringkasan keuangan. "
                "Jika pengguna menyebutkan beberapa pengeluaran sekaligus dalam satu pesan, panggil tool tambah_transaksi untuk masing-masing item."
            ),
        },
        {"role": "user", "content": pesan_user},
    ]

    msg = panggil_llm(messages, pakai_tools=True)
    if msg is None:
        return "Maaf, semua layanan AI sedang mencapai batas kuota. Coba lagi beberapa saat."

    # Jika AI memutuskan memanggil fungsi database
    if msg.tool_calls:
        tool_calls_clean = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ]
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": tool_calls_clean,
        })

        for tc in msg.tool_calls:
            nama_fungsi = tc.function.name
            argumen = json.loads(tc.function.arguments)
            print(f"[Agent Action] Menjalankan {nama_fungsi} dengan data: {argumen}")

            if nama_fungsi == "tambah_transaksi":
                hasil_tool = tambah_transaksi(**argumen)
            elif nama_fungsi == "cek_ringkasan_keuangan":
                hasil_tool = cek_ringkasan_keuangan()
            else:
                hasil_tool = {"error": "Fungsi tidak dikenal"}

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(hasil_tool),
            })

        # Minta AI merangkum hasil eksekusi database menjadi jawaban manusia
        final_msg = panggil_llm(messages, pakai_tools=False)
        return final_msg.content if final_msg else "Data berhasil diproses ke database."

    return msg.content