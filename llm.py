import os
import json
from google import genai
from google.genai import types
from openai import OpenAI
from dotenv import load_dotenv
from database import tambah_transaksi, cek_ringkasan_keuangan

load_dotenv()

SYSTEM_PROMPT = (
    "Kamu adalah Alter Shark, asisten AI pribadi yang cerdas, ringkas, dan santai. "
    "Gunakan tool yang tersedia untuk mencatat transaksi ke database atau mengecek ringkasan keuangan. "
    "Jika pengguna menyebutkan beberapa pengeluaran sekaligus dalam satu pesan, panggil tool tambah_transaksi untuk masing-masing item."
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
                    "keterangan": {
                        "type": "STRING",
                        "description": "Nama barang atau keperluan pengeluaran, misal: 'Kopi susu' atau 'Makan siang'",
                    },
                    "nominal": {
                        "type": "INTEGER",
                        "description": "Jumlah uang dalam Rupiah penuh tanpa titik/koma, misal: 18000",
                    },
                    "kategori": {
                        "type": "STRING",
                        "description": "Kategori pengeluaran: Makanan, Minuman, Transportasi, Kuliah, Hiburan, atau Lainnya",
                    },
                },
                "required": ["keterangan", "nominal", "kategori"],
            },
        ),
        types.FunctionDeclaration(
            name="cek_ringkasan_keuangan",
            description="Melihat total seluruh pengeluaran dan 5 riwayat transaksi terbaru dari database.",
            parameters={"type": "OBJECT", "properties": {}},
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
            "description": "Catat pengeluaran keuangan baru ke database jika pengguna menyebutkan membeli sesuatu atau mengeluarkan uang.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keterangan": {"type": "string", "description": "Nama barang atau keperluan pengeluaran"},
                    "nominal": {"type": "integer", "description": "Jumlah uang dalam Rupiah penuh tanpa titik/koma"},
                    "kategori": {"type": "string", "description": "Kategori pengeluaran: Makanan, Minuman, Transportasi, Kuliah, Hiburan, atau Lainnya"},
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

def eksekusi_tool(nama_fungsi: str, argumen: dict) -> dict:
    print(f"[Agent Action] Menjalankan {nama_fungsi} dengan data: {argumen}")
    if nama_fungsi == "tambah_transaksi":
        return tambah_transaksi(**argumen)
    elif nama_fungsi == "cek_ringkasan_keuangan":
        return cek_ringkasan_keuangan()
    return {"error": "Fungsi tidak dikenal"}

def coba_gemini(pesan_user: str) -> str:
    print("[Router] Menghubungi Gemini (SDK Resmi)...")
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=pesan_user)])]
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[GEMINI_TOOLS],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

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

        final_res = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
        )
        return final_res.text or "Berhasil diproses."

    return response.text or "Halo! Ada yang bisa dibantu?"

def jalankan_agent(pesan_user: str) -> str:
    # 1. Coba Gemini dulu
    try:
        return coba_gemini(pesan_user)
    except Exception as e:
        print(f"[Router] Gemini gagal ({e}). Lanjut fallback...")

    # 2. Lanjut ke Groq lalu OpenRouter jika Gemini gagal
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": pesan_user},
    ]

    for provider in FALLBACK_PROVIDERS:
        try:
            print(f"[Router] Menghubungi {provider['nama']}...")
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

                final_res = provider["client"].chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                )
                return final_res.choices[0].message.content

            return msg.content
        except Exception as e:
            print(f"[Router] {provider['nama']} gagal ({e}). Lanjut fallback...")

    return "Maaf, semua layanan AI sedang mencapai batas kuota. Coba lagi beberapa saat."