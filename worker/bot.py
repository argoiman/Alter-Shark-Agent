import os, httpx, discord

i = discord.Intents.default()
i.message_content = True
bot = discord.Client(intents=i)

@bot.event
async def on_message(m):
    if m.author.bot or not m.guild or not m.content:
        return
    async with httpx.AsyncClient(timeout=90) as c:
        r = await c.post(os.environ["API_URL"] + "/api/bot/discord", headers={"x-worker-secret": os.environ["BOT_WORKER_SECRET"]},
            json={"channel_id": str(m.channel.id), "guild_id": str(m.guild.id), "user_id": str(m.author.id), "username": m.author.name, "content": m.content})
    jawab = r.json().get("balasan") if r.status_code == 200 else None
    if jawab:
        await m.channel.send(jawab[:1900], allowed_mentions=discord.AllowedMentions.none())

bot.run(os.environ["DISCORD_BOT_TOKEN"])
