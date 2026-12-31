"""Pendengar Discord yang tipis: meneruskan pesan ke backend. Semua logika ada di backend."""
import asyncio
import json
import os

import httpx
import websockets

TOKEN = os.environ["DISCORD_BOT_TOKEN"]
BACKEND = os.environ["BACKEND_URL"].rstrip("/")
HEADERS = {"X-Internal-Secret": os.environ["INTERNAL_SECRET"]}
INTENTS = (1 << 0) | (1 << 9) | (1 << 15)   # GUILDS, GUILD_MESSAGES, MESSAGE_CONTENT
channels: set[str] = set()


async def post(client, path, body=None):
    try:
        res = await client.post(BACKEND + path, json=body or {}, headers=HEADERS, timeout=280)
        return res.json()
    except Exception as e:
        print(f"[backend] {path}: {e}")
        return {}


async def refresh(client, path):
    data = await post(client, path)
    if "channels" in data:
        channels.clear()
        channels.update(data["channels"])


async def heartbeat(ws, interval, state):
    while True:
        await asyncio.sleep(interval)
        await ws.send(json.dumps({"op": 1, "d": state["seq"]}))


async def ticker(client):
    while True:
        await asyncio.sleep(45)
        await refresh(client, "/internal/daemon/tick")


async def session(client):
    async with websockets.connect("wss://gateway.discord.gg/?v=10&encoding=json", max_size=None) as ws:
        state = {"seq": None, "bot_id": ""}
        hello = json.loads(await ws.recv())
        beat = asyncio.create_task(heartbeat(ws, hello["d"]["heartbeat_interval"] / 1000, state))
        await ws.send(json.dumps({"op": 2, "d": {"token": TOKEN, "intents": INTENTS, "properties": {
            "os": "linux", "browser": "alter-shark", "device": "alter-shark"}}}))
        pending = set()
        try:
            async for raw in ws:
                event = json.loads(raw)
                state["seq"] = event.get("s") or state["seq"]
                if event.get("op") in (7, 9):       # diminta sambung ulang
                    return
                kind, data = event.get("t"), event.get("d") or {}
                if kind == "READY":
                    state["bot_id"] = data["user"]["id"]
                    await refresh(client, "/internal/daemon/ready")
                    print("Gateway aktif")
                elif kind == "INTERACTION_CREATE":
                    continue                        # command ditangani lewat webhook
                elif kind == "MESSAGE_CREATE" and not data.get("author", {}).get("bot"):
                    if data["channel_id"] not in channels:
                        await refresh(client, "/internal/daemon/channels")
                    if data["channel_id"] in channels:
                        task = asyncio.create_task(post(client, "/internal/discord/message",
                                                        {"message": data, "bot_id": state["bot_id"]}))
                        pending.add(task)
                        task.add_done_callback(pending.discard)
        finally:
            beat.cancel()


async def main():
    async with httpx.AsyncClient() as client:
        tick = asyncio.create_task(ticker(client))
        delay = 2
        while True:
            try:
                await session(client)
                delay = 2
            except Exception as e:
                print(f"[gateway] {e}")
                delay = min(delay * 2, 60)
            await asyncio.sleep(delay)
        tick.cancel()


if __name__ == "__main__":
    asyncio.run(main())
