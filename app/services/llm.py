"""Fallback berurutan: Gemini -> Groq -> OpenRouter, semuanya lewat format chat completions."""
import base64

import httpx

from app import config

PROVIDERS = [
    ("GEMINI_API_KEY", "GEMINI_MODEL", "gemini-3.5-flash-lite",
     "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
    ("GROQ_API_KEY", "GROQ_MODEL", "qwen/qwen3.8-27b", "https://api.groq.com/openai/v1/chat/completions"),
    ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free",
     "https://openrouter.ai/api/v1/chat/completions"),
]


class LLMError(RuntimeError):
    pass


def complete(provider, messages, tools=None) -> dict:
    key_name, model_name, default, url = provider
    body = {"model": config.env(model_name, default), "messages": messages, "temperature": 0.3}
    if tools:
        body["tools"] = tools
    res = httpx.post(url, json=body, headers={"Authorization": f"Bearer {config.env(key_name)}"}, timeout=60.0)
    if res.status_code != 200:
        raise LLMError(f"{key_name}: HTTP {res.status_code} {res.text[:200]}")
    return res.json()["choices"][0]["message"]


def available() -> list:
    return [p for p in PROVIDERS if config.env(p[0])]


def text(messages: list) -> str:
    """Jawaban teks dari penyedia pertama yang berhasil, atau string kosong."""
    for provider in available():
        try:
            reply = (complete(provider, messages).get("content") or "").strip()
            if "</think>" in reply:
                reply = reply.split("</think>")[-1].strip()
            if reply:
                return reply
        except Exception as e:
            print(f"[llm] {e}")
    return ""


def describe_image(data: bytes, mime: str, instruction: str = "") -> str:
    prompt = instruction or "Tulis semua teks yang terlihat lalu jelaskan isi gambar ini secara ringkas."
    url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    messages = [{"role": "user", "content": [{"type": "text", "text": prompt},
                                             {"type": "image_url", "image_url": {"url": url}}]}]
    for provider in available():
        try:
            return complete(provider, messages).get("content") or ""
        except Exception as e:
            print(f"[vision] {e}")
    return ""
