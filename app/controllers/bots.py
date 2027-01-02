"""Webhook bot, endpoint internal daemon, setup, dan jadwal harian."""
import json

from starlette.background import BackgroundTask

from app import config
from app.controllers.base import HttpError, not_found
from app.models import db, records, users
from app.services import chat_session, discord_bot, discord_guilds, reminders, security, telegram_bot
from app.views import discord_commands as view


def telegram_webhook(ctx):
    if not security.same(ctx.headers.get("x-telegram-bot-api-secret-token", ""), config.env("TELEGRAM_WEBHOOK_SECRET")):
        not_found()
    telegram_bot.handle(ctx.data)
    return {"ok": True}


def _valid_signature(ctx) -> bool:
    try:
        from nacl.signing import VerifyKey
        VerifyKey(bytes.fromhex(config.require("DISCORD_PUBLIC_KEY"))).verify(
            ctx.headers.get("x-signature-timestamp", "").encode() + ctx.raw,
            bytes.fromhex(ctx.headers.get("x-signature-ed25519", "")))
        return True
    except Exception:
        return False


def discord_webhook(ctx):
    if not _valid_signature(ctx):
        raise HttpError(401, "Invalid request signature")
    payload = ctx.data
    kind = payload.get("type")
    if kind == 1:
        return {"type": 1}
    if kind == 3 and (payload.get("data") or {}).get("custom_id") == "ambil_otp_login":
        ctx.background = BackgroundTask(_otp, payload)
        return {"type": 5, "data": {"flags": 64}}
    if kind == 2:
        name = payload["data"]["name"]
        flags = 64 if name in view.PRIVATE_COMMANDS or name == "setup_otp" else 0
        ctx.background = BackgroundTask(discord_bot.handle, payload)
        return {"type": 5, "data": {"flags": flags}}
    return {"type": 4, "data": {"content": "Tidak dikenal.", "flags": 64}}


def _otp(payload):
    from app.services import discord_api
    try:
        text = discord_bot.otp_reply(payload)
    except Exception as e:
        print(f"[otp] {e}")
        text = "Gagal membuat kode. Coba tekan lagi."
    discord_api.edit_reply(payload["token"], text)


# ---- dipanggil daemon ----
def _internal(ctx):
    if not security.same(ctx.headers.get("x-internal-secret", ""), config.env("INTERNAL_SECRET")):
        not_found()


def _channels():
    return {"channels": [r["channel_id"] for r in chat_session.active_channels()]}


def daemon_channels(ctx):
    _internal(ctx)
    return _channels()


def daemon_ready(ctx):
    _internal(ctx)
    for row in chat_session.active_channels():
        chat_session.backfill(row)
    return _channels()


def daemon_tick(ctx):
    _internal(ctx)
    chat_session.sweep()
    reminders.run_due()          # cadangan kalau QStash tidak dipakai atau terlambat
    return _channels()


def daemon_message(ctx):
    _internal(ctx)
    data = ctx.data
    chat_session.on_message(data.get("message") or {}, str(data.get("bot_id") or ""))
    return {"ok": True}


# ---- setup & jadwal ----
def setup(ctx):
    """/api/setup?key=SETUP_KEY : siapkan database, webhook Telegram, dan slash command."""
    if not security.same(ctx.query.get("key", ""), config.env("SETUP_KEY")):
        not_found()
    result = {}
    steps = (("database", lambda: (db.ensure_schema(), users.admin()) and "siap"),
             ("telegram", lambda: telegram_bot.set_webhook().get("description")),
             ("discord_commands", discord_bot.register_commands))
    for name, step in steps:
        try:
            result[name] = step()
        except Exception as e:
            result[name] = f"GAGAL: {e}"
    return result


def reminder_hook(ctx):
    """Dipanggil Upstash QStash tepat pada waktu pengingat."""
    if not config.env("APP_SECRET") or not security.same(ctx.headers.get("x-hook-key", ""), reminders.hook_key()):
        not_found()
    return {"terkirim": reminders.run_due()}


def briefing(ctx):
    """Tugas harian (Vercel Cron): sinkron akses, pengingat, dan ringkasan pagi."""
    secret = config.env("CRON_SECRET")
    if not secret or not security.same(ctx.headers.get("authorization", ""), f"Bearer {secret}"):
        not_found()
    boss = users.admin()
    for user in users.with_discord()[:60]:       # cabut akses yang keluar server atau ganti peran
        try:
            discord_guilds.sync(user)
        except Exception as e:
            print(f"[sinkron harian] {e}")
    chat_session.sweep()
    due, queued = reminders.run_due(), reminders.sweep()
    sent = 0
    people = {u["id"]: u for u in users.subscribers()}
    people[boss["id"]] = users.get(boss["id"])          # admin selalu dapat ringkasan
    for user in list(people.values())[:60]:
        try:
            reminders.deliver(user, reminders.briefing_text(user))
            sent += 1
        except Exception as e:
            print(f"[ringkasan] {type(e).__name__}: {e}")
    return {"ringkasan": sent, "pengingat": due, "dijadwalkan": queued}
