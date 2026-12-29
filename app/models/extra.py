import os, contextvars
from psycopg2.extras import RealDictCursor
from app.models.database import get_connection

KONTEKS = contextvars.ContextVar("konteks", default="")
_siap = False

def q(sql, p=()):
    with get_connection() as c:
        with c.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, p)
            rows = [dict(r) for r in cur.fetchall()] if cur.description else []
    c.close()
    return rows

def siapkan():
    global _siap
    if _siap: return
    q("""ALTER TABLE arsip_file ADD COLUMN IF NOT EXISTS uploader_id INTEGER, ADD COLUMN IF NOT EXISTS hidden BOOLEAN DEFAULT FALSE, ADD COLUMN IF NOT EXISTS isi TEXT DEFAULT '';
    ALTER TABLE users ADD COLUMN IF NOT EXISTS suspended BOOLEAN DEFAULT FALSE;
    CREATE TABLE IF NOT EXISTS upload_chunks(uid INT, upload_id TEXT, idx INT, data BYTEA, at TIMESTAMP DEFAULT NOW(), PRIMARY KEY(uid,upload_id,idx));
    CREATE TABLE IF NOT EXISTS audit_log(id SERIAL PRIMARY KEY, aksi TEXT, pelaku TEXT, at TIMESTAMP DEFAULT NOW());
    CREATE TABLE IF NOT EXISTS server_memory(id SERIAL PRIMARY KEY, guild_id TEXT, author TEXT, isi TEXT, at TIMESTAMP DEFAULT NOW());
    CREATE TABLE IF NOT EXISTS chat_sessions(channel_id TEXT PRIMARY KEY, last TIMESTAMP DEFAULT NOW());""")
    q("""CREATE TABLE IF NOT EXISTS catatan(id SERIAL PRIMARY KEY, user_id INT, topik TEXT, isi TEXT);
    CREATE TABLE IF NOT EXISTS chat_rooms(id SERIAL PRIMARY KEY, user_id INT, nama TEXT);""")
    _siap = True

def log(aksi, pelaku):
    q("INSERT INTO audit_log(aksi,pelaku) VALUES(%s,%s)", (aksi, str(pelaku)))

def terlalu_sering(kunci, batas):
    siapkan()
    n = q("SELECT COUNT(*) n FROM audit_log WHERE aksi='hit' AND pelaku=%s AND at>NOW()-INTERVAL '1 minute'", (kunci,))[0]["n"]
    log("hit", kunci)
    return n >= batas

def memori_server(guild_ids):
    rows = q("SELECT author,isi FROM server_memory WHERE guild_id=ANY(%s) ORDER BY id DESC LIMIT 30", (list(guild_ids),))
    return "".join(f"- {r['author']}: {r['isi']}\n" for r in rows)

def relevan(uid, tanya):
    kata = {k for k in tanya.lower().split() if len(k) > 3}
    rows = q("SELECT nama_file AS j, isi FROM arsip_file WHERE uploader_id=%s AND NOT hidden AND isi<>'' UNION ALL SELECT topik, isi FROM catatan WHERE user_id=%s", (uid, uid))
    rows.sort(key=lambda r: -sum(k in (r["j"] + r["isi"]).lower() for k in kata))
    return "".join(f"[{r['j']}]\n{r['isi'][:2000]}\n" for r in rows[:4])

def konteks_web(uid, tanya=""):
    siapkan()
    g = [r["guild_id"] for r in q("SELECT guild_id FROM user_discord_guilds WHERE user_id=%s", (uid,))]
    return relevan(uid, tanya) + (memori_server(g) if g else "")
