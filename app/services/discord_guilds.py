"""Peran di server Discord: Owner = pembuat server atau pemilik izin Administrator."""
from app.models import users
from app.services import discord_api

ADMINISTRATOR = 0x8


def is_manager(guild: dict, member: dict, discord_id: str) -> bool:
    """guild: objek server (owner_id, roles). member: objek anggota (roles, permissions)."""
    if guild.get("owner_id") == discord_id:
        return True
    if int(member.get("permissions") or 0) & ADMINISTRATOR:      # ada di interaksi
        return True
    mine = set(member.get("roles") or []) | {guild.get("id")}    # @everyone ber-ID sama dengan server
    return any(int(r.get("permissions") or 0) & ADMINISTRATOR for r in guild.get("roles") or [] if r["id"] in mine)


def sync(user: dict):
    """Cek ulang keanggotaan dan peran di semua server yang dipasangi bot."""
    from app.services.discord_bot import guild_allowed
    known = {g["guild_id"] for g in users.guilds(user["id"])}
    try:
        known |= {g["id"] for g in discord_api.call("GET", "/users/@me/guilds")}
    except Exception as e:
        print(f"[sinkron] {e}")
    did = user["discord_user_id"]
    for guild_id in known:
        if not guild_allowed(guild_id):
            continue
        try:
            member = discord_api.call("GET", f"/guilds/{guild_id}/members/{did}")
            guild = discord_api.call("GET", f"/guilds/{guild_id}")
        except Exception as e:
            if ": 404 " in str(e):                # bukan anggota lagi
                users.remove_guild(user["id"], guild_id)
            else:
                print(f"[sinkron] {e}")
            continue
        users.add_guild(user["id"], guild_id, guild.get("name", ""), is_manager(guild, member, did))
