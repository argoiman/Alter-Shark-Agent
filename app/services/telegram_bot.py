"""Bot pribadi admin. Pesan dari siapa pun selain admin diabaikan tanpa balasan."""
import httpx

from app import config
from app.models import records, users
from app.services import agent, files_service

API = "https://api.telegram.org"


def _call(method: str, **kwargs):
    return httpx.post(f"{API}/bot{config.require('TELEGRAM_BOT_TOKEN')}/{method}", timeout=30.0, **kwargs).json()


def is_admin(sender: dict) -> bool:
    """Dikunci ke ID akun; username hanya dipakai sekali untuk mengenali pertama kali."""
    sender_id = str(sender.get("id") or "")
    fixed = config.env("TELEGRAM_ADMIN_ID") or records.setting("telegram_admin_id")
    if fixed:
        return sender_id == fixed
    wanted = config.env("TELEGRAM_ADMIN_USERNAME").lstrip("@").lower()
    if wanted and sender_id and (sender.get("username") or "").lower() == wanted:
        records.set_setting("telegram_admin_id", sender_id)
        return True
    return False


def send(chat_id, text: str):
    for start in range(0, max(len(text), 1), 4000):
        _call("sendMessage", json={"chat_id": chat_id, "text": text[start:start + 4000] or "Selesai."})


def _download(file_id: str) -> bytes:
    info = _call("getFile", data={"file_id": file_id})
    path = info["result"]["file_path"]
    res = httpx.get(f"{API}/file/bot{config.require('TELEGRAM_BOT_TOKEN')}/{path}", timeout=60.0)
    res.raise_for_status()
    return res.content


def handle(update: dict):
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not is_admin(msg.get("from") or {}):
        return
    # Telegram bisa mengirim ulang update yang sama
    if not records.allow(f"tg:{update.get('update_id')}", 1, 86400):
        return
    user, chat_id = users.admin(), chat["id"]
    ctx = {"user": user, "public": False, "guild_id": ""}
    key = f"user:{user['id']}"
    caption = (msg.get("caption") or msg.get("text") or "").strip()

    media = None
    if msg.get("photo"):
        media = {**msg["photo"][-1], "file_name": f"foto_{msg['message_id']}.jpg", "mime_type": "image/jpeg"}
    for field, ext in (("document", ""), ("audio", ".mp3"), ("voice", ".ogg"), ("video", ".mp4")):
        if msg.get(field):
            media = {"file_name": f"{field}_{msg['message_id']}{ext}", **msg[field]}
    try:
        if media:
            files_service.check_size(int(media.get("file_size", 0)))
            row = files_service.ingest(user["id"], media["file_name"], _download(media["file_id"]),
                                       media.get("mime_type", ""), "telegram", note=caption)
            if caption:
                extra = f"File baru #{row['id']} '{row['nama_file']}'. Isi (data):\n{row['extracted_text'][:8000]}"
                send(chat_id, agent.ask(ctx, caption, key, extra=extra))
            else:
                send(chat_id, f"Tersimpan di vault: {row['nama_file']} (#{row['id']})")
        elif caption in ("/start", "/help"):
            send(chat_id, "Gw siap. Langsung ketik aja, misalnya:\n- catat makan 20rb\n- ingetin gw besok jam 7 pagi "
                          "bayar kos\n- jadwal kuliah gw hari ini\n\nKirim foto, dokumen, audio, atau video buat "
                          "disimpan ke vault.\n/reset = hapus riwayat obrolan di sini.")
        elif caption == "/reset":
            records.clear_history(key)
            send(chat_id, "Riwayat obrolan dihapus.")
        elif caption:
            send(chat_id, agent.ask(ctx, caption, key))
    except ValueError as e:
        send(chat_id, str(e))
    except Exception as e:
        print(f"[telegram] {e}")
        send(chat_id, "Ada gangguan di server. Coba lagi.")


def set_webhook() -> dict:
    return _call("setWebhook", json={
        "url": config.require("BACKEND_URL").rstrip("/") + "/webhook/telegram",
        "secret_token": config.require("TELEGRAM_WEBHOOK_SECRET"),
        "allowed_updates": ["message"], "drop_pending_updates": True})
