"""Sesi /chat: siapa yang boleh menutup, pengumpulan pesan, dan kapan bot menyahut."""
import re
from datetime import datetime, timezone

from app import config
from app.models import db, records, users
from app.services import agent, daemon, discord_api, files_service
from app.views import discord_commands as view


def get(channel_id):
    return db.one("SELECT * FROM chat_sessions WHERE channel_id=%s AND active", (str(channel_id),))


def active_channels() -> list:
    return db.many("SELECT * FROM chat_sessions WHERE active")


def _expired(row) -> bool:
    return (datetime.now(timezone.utc) - row["last_activity"]).total_seconds() > config.CHAT_IDLE_MINUTES * 60


def start(channel_id, guild_id, user_discord_id, interaction_id) -> str:
    row = get(channel_id)
    if row and not _expired(row):
        return "Sesi chat di channel ini sudah aktif."
    if row:
        stop(row, announce=False)
    db.execute("INSERT INTO chat_sessions (channel_id, guild_id, started_by, start_message_id) VALUES (%s,%s,%s,%s) "
               "ON CONFLICT (channel_id) DO UPDATE SET guild_id=EXCLUDED.guild_id, started_by=EXCLUDED.started_by, "
               "start_message_id=EXCLUDED.start_message_id, last_activity=now(), active=TRUE",
               (str(channel_id), str(guild_id), str(user_discord_id), str(interaction_id)))
    if daemon.scale(1):
        return view.NOTICE_ON + " Tunggu sebentar sampai bot siap menyahut."
    return view.NOTICE_ON + " (Balasan otomatis belum aktif; obrolan tetap dikumpulkan saat /stopchat.)"


def may_stop(row, discord_id: str) -> bool:
    if row["started_by"] == str(discord_id):
        return True
    user = users.by_discord(discord_id)
    if not user:
        return False
    return user["role"] == "admin" or any(
        g["guild_id"] == row["guild_id"] and g["is_owner"] for g in users.guilds(user["id"]))


def store_message(row, msg: dict) -> bool:
    """Simpan teks dan lampiran sekali saja (dikunci ID pesan)."""
    author = msg.get("author") or {}
    if author.get("bot") or not author.get("id"):
        return False
    attachments = msg.get("attachments") or []
    text = (msg.get("content") or "").strip()
    note = " ".join(f"[file: {a.get('filename')}]" for a in attachments)
    body = f"{text} {note}".strip()
    if not body:
        return False
    name = author.get("global_name") or author.get("username", "?")
    if not records.save_message(row["guild_id"], row["channel_id"], msg["id"], author["id"],
                                f"{name} (@{author.get('username', '?')})", body, msg.get("timestamp")):
        return False
    if attachments:
        user = users.from_discord(author["id"], author.get("username", ""), name)
        users.add_guild(user["id"], row["guild_id"])
        for item in attachments[:5]:
            try:
                files_service.check_size(int(item.get("size", 0)))
                files_service.ingest(user["id"], item.get("filename", "file"), discord_api.download(item["url"]),
                                     item.get("content_type", ""), "discord_chat", row["guild_id"], text[:300])
            except Exception as e:
                print(f"[lampiran] {e}")
    return True


def backfill(row) -> int:
    """Kumpulkan pesan yang terlewat; berhenti di jeda lebih dari batas diam."""
    try:
        messages = discord_api.messages_after(row["channel_id"], row["start_message_id"])
    except Exception as e:
        print(f"[backfill] {e}")
        return 0
    count, previous = 0, None
    for msg in messages:
        stamp = datetime.fromisoformat(msg["timestamp"].replace("Z", "+00:00"))
        if previous and (stamp - previous).total_seconds() > config.CHAT_IDLE_MINUTES * 60:
            break
        previous = stamp
        count += store_message(row, msg)
    return count


def stop(row, announce: bool = True, collect: bool = True):
    db.execute("UPDATE chat_sessions SET active=FALSE WHERE channel_id=%s", (row["channel_id"],))
    if collect:
        backfill(row)
    if announce:
        try:
            discord_api.send(row["channel_id"], view.NOTICE_OFF)
        except Exception as e:
            print(f"[stopchat] {e}")
    if not active_channels():
        daemon.scale(0)


def sweep() -> int:
    """Tutup sesi yang diam terlalu lama."""
    rows = active_channels()
    idle = [r for r in rows if _expired(r)]
    for row in idle:
        stop(row)
    if not rows:
        daemon.scale(0)
    return len(rows) - len(idle)


_NAMA = re.compile(r"\b(alter\s*shark|shark|bot)\b", re.I)
_TANYA = re.compile(r"\?|\b(apa|apakah|gimana|bagaimana|kenapa|kapan|siapa|berapa|dimana|tolong|cariin|cek|jelasin)\b", re.I)


def addressed(msg: dict, bot_id: str, bot_spoke_recently: bool) -> str:
    """'ya' = pasti buat bot, 'tidak' = buat orang lain, 'ragu' = biar model yang menilai."""
    mentions = [m.get("id") for m in msg.get("mentions") or []]
    replied = ((msg.get("referenced_message") or {}).get("author") or {}).get("id")
    text = msg.get("content") or ""
    if bot_id in mentions or replied == bot_id or _NAMA.search(text):
        return "ya"
    if mentions or replied or msg.get("mention_everyone"):
        return "tidak"
    if _TANYA.search(text) or bot_spoke_recently:
        return "ragu"
    return "tidak"


def on_message(msg: dict, bot_id: str):
    row = get(msg.get("channel_id"))
    if not row:
        return
    if _expired(row):
        stop(row, collect=False)
        return
    if not store_message(row, msg):
        return
    db.execute("UPDATE chat_sessions SET last_activity=now() WHERE channel_id=%s", (row["channel_id"],))
    key = f"discord:{row['channel_id']}"
    recent = records.history(key, 1)
    spoke = bool(recent) and recent[-1]["role"] == "assistant" and (
        datetime.now(timezone.utc).replace(tzinfo=None) - recent[-1]["created_at"]).total_seconds() < 120
    verdict = addressed(msg, bot_id, spoke)
    text = (msg.get("content") or "").strip()
    if verdict == "tidak" or not text:
        return
    if not records.allow(f"chat:{row['channel_id']}", 20, 60):
        return
    author = msg["author"]
    user = users.from_discord(author["id"], author.get("username", ""), author.get("global_name") or "")
    users.add_guild(user["id"], row["guild_id"])
    if not user["is_active"]:
        return
    extra = ("" if verdict == "ya" else
             f"Pesan terakhir belum tentu ditujukan ke lu. Kalau itu obrolan antar teman, balas persis {agent.SKIP}. "
             f"Kalau ragu, balas {agent.SKIP}.")
    answer = agent.ask({"user": user, "public": True, "guild_id": row["guild_id"], "channel_id": row["channel_id"],
                        "message_id": msg["id"]}, text, key, extra=extra)
    if answer != agent.SKIP:
        discord_api.send(row["channel_id"], answer, msg["id"])
