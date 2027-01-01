"""Slash command, tombol OTP, dan pemasangan channel OTP."""
from app.models import files, records, users
from app.services import (agent, chat_session, discord_api, discord_guilds, files_service, security, sheets_service)
from app import config
from app.views import discord_commands as view

OTP_CHANNEL = "alter-shark-otp"


def guild_allowed(guild_id: str) -> bool:
    allowed = [g.strip() for g in config.env("ALLOWED_DISCORD_GUILD_IDS").split(",") if g.strip()]
    return not allowed or str(guild_id) in allowed


def identify(payload: dict):
    """Akun pengguna yang berinteraksi (username asli, bukan nickname) beserta status owner server."""
    info = (payload.get("member") or {}).get("user") or payload.get("user") or {}
    user = users.from_discord(info["id"], info.get("username", ""), info.get("global_name") or "")
    guild_id = payload.get("guild_id") or ""
    guild_name, is_owner = "", None
    if guild_id:
        try:
            guild = discord_api.call("GET", f"/guilds/{guild_id}")
            guild_name = guild.get("name", "")
            is_owner = discord_guilds.is_manager(guild, payload.get("member") or {}, info["id"])
        except Exception as e:
            print(f"[guild] {e}")
        users.add_guild(user["id"], guild_id, guild_name, is_owner)
    return user, info, guild_id, guild_name, bool(is_owner)


def otp_reply(payload: dict) -> str:
    if not guild_allowed(payload.get("guild_id", "")):
        return "Server ini belum diizinkan."
    user, info, guild_id, guild_name, is_owner = identify(payload)
    if not user["is_active"]:
        return "Akun lu sedang dinonaktifkan."
    code = users.create_otp(info["id"], info.get("username", ""), guild_id, guild_name, is_owner)
    return f"Kode OTP lu: {code}\nUsername: {info.get('username')}\nBerlaku 5 menit, sekali pakai."


def setup_otp(guild_id: str) -> str:
    channels = discord_api.call("GET", f"/guilds/{guild_id}/channels")
    channel = next((c for c in channels if c.get("name") == OTP_CHANNEL and c.get("type") == 0), None)
    if not channel:
        bot_id = discord_api.call("GET", "/users/@me")["id"]
        channel = discord_api.call("POST", f"/guilds/{guild_id}/channels", json={
            "name": OTP_CHANNEL, "type": 0, "permission_overwrites": [
                {"id": guild_id, "type": 0, "deny": "2048", "allow": "1024"},     # semua: lihat, tanpa kirim
                {"id": bot_id, "type": 1, "allow": "3072", "deny": "0"}]})
    discord_api.call("POST", f"/channels/{channel['id']}/messages", json=view.OTP_PANEL)
    return f"Panel OTP siap di <#{channel['id']}>."


def handle(payload: dict):
    """Jalan di background setelah Discord menerima balasan 'sedang memproses'."""
    token = payload.get("token", "")
    try:
        discord_api.edit_reply(token, _command(payload))
    except (ValueError, LookupError) as e:
        discord_api.edit_reply(token, str(e) or "Data yang dicari tidak ada.")
    except Exception as e:
        print(f"[discord] {e}")
        discord_api.edit_reply(token, "Ada gangguan di server. Coba lagi.")


def _options(items) -> dict:
    return {o["name"]: o.get("value") for o in items or []}


def _command(p: dict) -> str:
    data = p["data"]
    name = data["name"]
    if name == "bantuan":
        return view.help_text()
    guild_id = p.get("guild_id") or ""
    if guild_id and not guild_allowed(guild_id):
        return "Server ini belum diizinkan."
    user, info, guild_id, _, is_owner = identify(p)
    if not user["is_active"]:
        return "Akun lu sedang dinonaktifkan."
    if not records.allow(f"cmd:{info['id']}", 20, 60):
        return "Kebanyakan permintaan. Tunggu sebentar."
    opts = _options(data.get("options"))
    uid, channel_id = user["id"], p.get("channel_id", "")

    if name in ("chat", "stopchat", "catat_server", "setup_otp") and not guild_id:
        return "Command ini cuma bisa dipakai di server."
    if name == "chat":
        return chat_session.start(channel_id, guild_id, info["id"], p["id"])
    if name == "stopchat":
        row = chat_session.get(channel_id)
        if not row:
            return "Tidak ada sesi chat aktif di channel ini."
        if not chat_session.may_stop(row, info["id"]):
            return "Yang bisa menutup cuma pemulai sesi, owner server, atau admin."
        chat_session.stop(row, announce=False)
        return view.NOTICE_OFF
    if name == "setup_otp":
        if not (is_owner or user["role"] == "admin"):
            return "Cuma owner server atau admin."
        return setup_otp(guild_id)
    if name == "tanya":
        return agent.ask({"user": user, "public": False, "guild_id": guild_id}, opts["pesan"], f"user:{uid}")
    if name == "reset_chat":
        records.clear_history(f"user:{uid}")
        return "Riwayat obrolan pribadi sudah dihapus."
    if name == "profil":
        facts = records.profile(uid)
        return "\n".join(f"- {f['fakta']}" for f in facts) or "Belum ada yang gw ingat soal lu."
    if name == "catat_server":
        records.add_server_note(guild_id, info["id"], info.get("username", ""), opts["judul"], opts["isi"])
        return f"Tersimpan di konteks server: {opts['judul']}"
    if name == "materi":
        scope = [guild_id] if guild_id else [g["guild_id"] for g in users.guilds(uid)]
        rows = records.server_context(scope, opts.get("kata") or "", 8)
        return "\n".join(f"- {r['penulis']}: {r['teks'][:180]}" for r in rows) or "Belum ada yang cocok."
    if name == "upload":
        attachment = data["resolved"]["attachments"][opts["file"]]
        files_service.check_size(int(attachment.get("size", 0)))
        row = files_service.ingest(uid, attachment.get("filename", "file"),
                                   discord_api.download(attachment["url"]),
                                   attachment.get("content_type", ""), "discord")
        return f"Tersimpan di vault pribadi: {row['nama_file']} (#{row['id']})"
    if name == "file":
        rows = files.mine(uid, opts.get("kata") or "", 8)
        base = config.require("BACKEND_URL").rstrip("/")
        return "\n".join(f"#{r['id']} [{r['nama_file']}](<{base}/api/download?t={security.sign_download(r['id'])}>)"
                         for r in rows) or "File yang dicari tidak ada."
    if name == "sheet":
        sub = data["options"][0]
        args = _options(sub.get("options"))
        if sub["name"] == "tambah":
            row = sheets_service.register(uid, args["link"], args.get("nama") or "")
            return f"Sheet terdaftar: #{row['id']} {row['name']}"
        if sub["name"] == "hapus":
            return "Dihapus dari daftar." if sheets_service.remove(uid, args["id"]) else "Data yang dicari tidak ada."
        return "\n".join(f"#{s['id']} {s['name']}" for s in sheets_service.listing(uid)) or "Belum ada sheet."
    return "Command tidak dikenal. Coba /bantuan."


def register_commands() -> int:
    app_id = config.require("DISCORD_APPLICATION_ID")
    return len(discord_api.call("PUT", f"/applications/{app_id}/commands", json=view.COMMANDS))
