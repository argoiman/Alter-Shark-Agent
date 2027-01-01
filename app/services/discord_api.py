import httpx

from app import config

API = "https://discord.com/api/v10"


def call(method: str, path: str, **kwargs):
    res = httpx.request(method, API + path, headers={"Authorization": f"Bot {config.require('DISCORD_BOT_TOKEN')}"},
                        timeout=20.0, **kwargs)
    if res.status_code >= 300:
        raise RuntimeError(f"Discord {method} {path}: {res.status_code} {res.text[:200]}")
    return res.json() if res.content else {}


def send(channel_id: str, text: str, reply_to: str = ""):
    body = {"content": text[:1990], "allowed_mentions": {"parse": []}}
    if reply_to:
        body["message_reference"] = {"message_id": reply_to, "fail_if_not_exists": False}
    return call("POST", f"/channels/{channel_id}/messages", json=body)


def edit_reply(interaction_token: str, text: str):
    app_id = config.require("DISCORD_APPLICATION_ID")
    httpx.patch(f"{API}/webhooks/{app_id}/{interaction_token}/messages/@original",
                json={"content": (text or "Selesai.")[:1990], "allowed_mentions": {"parse": []}}, timeout=20.0)


def messages_after(channel_id: str, after_id: str, max_pages: int = 5) -> list:
    """Ambil pesan setelah titik tertentu, urut dari yang terlama."""
    found = []
    for _ in range(max_pages):
        batch = call("GET", f"/channels/{channel_id}/messages", params={"after": after_id or "0", "limit": 100})
        if not batch:
            break
        batch.sort(key=lambda m: int(m["id"]))
        found += batch
        after_id = batch[-1]["id"]
        if len(batch) < 100:
            break
    return found


def download(url: str) -> bytes:
    if not url.startswith(("https://cdn.discordapp.com/", "https://media.discordapp.net/")):
        raise ValueError("Sumber lampiran tidak dikenal.")
    res = httpx.get(url, timeout=60.0)
    res.raise_for_status()
    return res.content
