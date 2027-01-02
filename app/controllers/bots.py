"""Webhook bot, endpoint internal daemon, setup, dan jadwal harian."""
import json

from starlette.background import BackgroundTask

from app import config
from app.controllers.base import HttpError, Json, not_found
from app.models import db, records, users
from app.services import chat_session, discord_bot, discord_guilds, security, telegram_bot, timeutil, web_search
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


def briefing(ctx):
    """Ringkasan pagi ke Telegram admin (dipicu Vercel Cron)."""
    secret = config.env("CRON_SECRET")
    if not secret or not security.same(ctx.headers.get("authorization", ""), f"Bearer {secret}"):
        not_found()
    boss = users.admin()
    for user in users.with_discord()[:60]:       # cabut akses yang keluar server atau ganti peran
        try:
            discord_guilds.sync(user)
        except Exception as e:
            print(f"[sinkron harian] {e}")
    chat_id = config.env("TELEGRAM_ADMIN_ID") or records.setting("telegram_admin_id")
    chat_session.sweep()
    if not chat_id:
        return Json({"sent": False, "reason": "Admin belum pernah chat ke bot."})
    tz = boss["timezone"] or "Asia/Jakarta"
    today = timeutil.sekarang(tz)
    lines = [f"Pagi! Ringkasan {timeutil.format_waktu(today, tz)}", ""]
    tasks = records.tasks(boss["id"], "pending")
    lines.append(f"Tugas belum selesai: {len(tasks)}")
    for t in tasks[:8]:
        late = " (LEWAT)" if t["deadline_at"] and t["deadline_at"] < today else ""
        lines.append(f"- {t['judul']}: {timeutil.format_waktu(t['deadline_at'], tz) or t['deadline']}{late}")
    money = records.finance_summary(boss["id"], tz)
    lines.append(f"\nPengeluaran bulan ini: Rp{money['bulan_ini']:,}".replace(",", "."))
    lines.append(f"Pemasukan bulan ini: Rp{money['masuk_bulan_ini']:,}".replace(",", "."))
    lines.append(f"Saldo: Rp{money['saldo']:,}".replace(",", "."))
    city = config.env("DEFAULT_CITY")
    if city:
        weather = web_search.cek_cuaca(city)
        if weather.get("status") == "berhasil" and weather.get("prakiraan_harian"):
            day = weather["prakiraan_harian"][0]
            lines.append(f"Cuaca {city}: {day['kondisi']}, peluang hujan {day['peluang_hujan_persen']}%")
    telegram_bot.send(chat_id, "\n".join(lines))
    return {"sent": True}
