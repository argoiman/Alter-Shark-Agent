import os
import asyncio
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from database import init_db, ambil_semua_transaksi, ambil_semua_tugas, ambil_semua_memori
from llm import jalankan_agent

load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
IS_VERCEL = os.getenv("VERCEL") == "1"

async def telegram_polling_loop():
    """Mendengarkan chat masuk dari @go_alter_shark_bot secara real-time (untuk lokal/Codespaces)."""
    offset = 0
    async with httpx.AsyncClient(timeout=35.0) as client:
        await client.get(f"{TELEGRAM_API}/deleteWebhook")
        print("Bot Telegram @go_alter_shark_bot siap menerima pesan (Mode Polling)!")

        while True:
            try:
                res = await client.get(
                    f"{TELEGRAM_API}/getUpdates",
                    params={"offset": offset, "timeout": 25},
                )
                data = res.json()

                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    message = update.get("message")
                    if not message or "text" not in message:
                        continue

                    chat_id = message["chat"]["id"]
                    user_text = message["text"]
                    nama = message["from"].get("first_name", "User")
                    print(f"\n[Telegram Masuk] {nama} (ID: {chat_id}): {user_text}")

                    balasan = await asyncio.to_thread(jalankan_agent, user_text)

                    await client.post(
                        f"{TELEGRAM_API}/sendMessage",
                        json={"chat_id": chat_id, "text": balasan},
                    )
            except Exception as e:
                print(f"[Polling Error] {e}")
                await asyncio.sleep(3)

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
    except Exception as e:
        print(f"[DB Init Warning] {e}")

    task = None
    if not IS_VERCEL:
        task = asyncio.create_task(telegram_polling_loop())

    yield

    if task:
        task.cancel()

app = FastAPI(title="Alter Shark AI Agent API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {
        "status": "online",
        "agent": "Alter Shark AI",
        "mode": "webhook" if IS_VERCEL else "polling",
    }

@app.get("/api/transaksi")
def get_transaksi():
    init_db()
    return {"data": ambil_semua_transaksi()}

@app.get("/api/tugas")
def get_tugas():
    init_db()
    return {"data": ambil_semua_tugas()}

@app.get("/api/memori")
def get_memori():
    init_db()
    return {"data": ambil_semua_memori()}

@app.get("/setup-webhook")
def setup_webhook(request: Request):
    """Buka URL ini sekali di browser setelah deploy ke Vercel untuk mendaftarkan webhook."""
    init_db()
    base_url = str(request.base_url).rstrip("/").replace("http://", "https://")
    webhook_url = f"{base_url}/webhook/telegram"
    res = httpx.get(f"{TELEGRAM_API}/setWebhook", params={"url": webhook_url})
    return {
        "webhook_url": webhook_url,
        "telegram_response": res.json(),
    }

@app.post("/webhook/telegram")
def telegram_webhook(update: dict):
    """Menerima pesan langsung dari Telegram saat berjalan di Vercel."""
    try:
        message = update.get("message")
        if not message or "text" not in message:
            return {"ok": True}

        chat_id = message["chat"]["id"]
        user_text = message["text"]

        balasan = jalankan_agent(user_text)

        httpx.post(
            f"{TELEGRAM_API}/sendMessage",
            json={"chat_id": chat_id, "text": balasan},
            timeout=20.0,
        )
    except Exception as e:
        print(f"[Webhook Error] {e}")

    return {"ok": True}