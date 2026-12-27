import os
from dotenv import load_dotenv
from google import genai
from groq import Groq
from openai import OpenAI

# 1. Muat semua API Key dari file .env
load_dotenv()

gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
openrouter_client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
)

def ask_llm_with_fallback(prompt: str) -> str:
    # LAPIS 1: Coba Google Gemini terlebih dahulu
    try:
        print("[Router] Mencoba Gemini...")
        response = gemini_client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        return response.text
    except Exception as e:
        print(f"[Router] Gemini gagal/limit ({e}). Beralih ke Groq...")

    # LAPIS 2: Fallback ke Groq
    try:
        print("[Router] Mencoba Groq...")
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"[Router] Groq gagal/limit ({e}). Beralih ke OpenRouter...")

    # LAPIS 3: Fallback terakhir ke OpenRouter (:free)
    try:
        print("[Router] Mencoba OpenRouter (:free)...")
        response = openrouter_client.chat.completions.create(
            model="meta-llama/llama-3.3-70b-instruct:free",
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"Semua provider AI sedang tidak tersedia: {e}"

# Uji coba jalankan langsung
if __name__ == "__main__":
    hasil = ask_llm_with_fallback("Halo! Jelaskan dalam 2 kalimat apa itu AI Agent.")
    print("\nJawaban AI:\n", hasil)
