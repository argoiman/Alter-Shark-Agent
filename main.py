import os
import asyncio
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from database import init_db, ambil_semua_transaksi
from llm import jalankan_agent

load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

async def telegram_polling_loop():
    """Mendengarkan chat masuk dari @go_alter_shark_bot secara real-time."""
    offset = 0
    async with httpx.AsyncClient(timeout=35.0) as client:
        # Pastikan tidak ada webhook lama yang bentrok
        await client.get(f"{TELEGRAM_API}/deleteWebhook")
        print("Bot Telegram @go_alter_shark_bot siap menerima pesan!")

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

                    # Jalankan AI Agent di thread terpisah agar server tetap responsif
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
    init_db()
    task = asyncio.create_task(telegram_polling_loop())
    yield
    task.cancel()

app = FastAPI(title="Alter Shark AI Agent API", lifespan=lifespan)

# Izinkan akses dari domain Web App InfinityFree kamu nanti
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {"status": "online", "agent": "Alter Shark AI"}

@app.get("/api/transaksi")
def get_transaksi():
    return {"data": ambil_semua_transaksi()}