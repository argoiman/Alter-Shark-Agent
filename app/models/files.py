from app.models import db

COLS = ("id, user_id, nama_file, tipe_file, ukuran_kb, mime, source, guild_id, status, is_deleted, "
        "owner_removed, keterangan, deskripsi, created_at")
MILIK = "user_id=%s AND NOT is_deleted AND NOT owner_removed AND status='ready'"


def create(user_id, name, kind, size, mime, source, guild_id="", status="ready", note=""):
    return db.one("INSERT INTO arsip_file (user_id, nama_file, tipe_file, ukuran_kb, mime, source, guild_id, "
                  "status, keterangan) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING " + COLS,
                  (user_id, name[:200], kind, max(1, size // 1024), mime[:120], source, guild_id, status, note[:500]))


def get(file_id):
    return db.one(f"SELECT {COLS}, file_ref, extracted_text FROM arsip_file WHERE id=%s", (file_id,))


def owned(user_id, file_id):
    """File yang masih ada di vault pemiliknya, atau None."""
    return db.one(f"SELECT {COLS}, file_ref, extracted_text FROM arsip_file WHERE id=%s AND {MILIK}",
                  (file_id, user_id))


def add_part(file_id, seq, ref, size, msg_ref=""):
    db.execute("INSERT INTO file_parts (file_id, seq, file_ref, size, msg_ref) VALUES (%s,%s,%s,%s,%s) "
               "ON CONFLICT (file_id, seq) DO UPDATE SET file_ref=EXCLUDED.file_ref, size=EXCLUDED.size, "
               "msg_ref=EXCLUDED.msg_ref", (file_id, seq, ref, size, msg_ref))


def parts(file_id):
    return db.many("SELECT seq, file_ref, size, msg_ref FROM file_parts WHERE file_id=%s ORDER BY seq", (file_id,))


def finish(file_id, text, size):
    db.execute("UPDATE arsip_file SET status='ready', extracted_text=%s, ukuran_kb=%s WHERE id=%s",
               (text, max(1, size // 1024), file_id))


def update(file_id, name=None, description=None):
    db.execute("UPDATE arsip_file SET nama_file=COALESCE(%s, nama_file), deskripsi=COALESCE(%s, deskripsi) "
               "WHERE id=%s", (name, description, file_id))


def mine(user_id, query="", limit=100):
    """Semua kata cocok dulu; kalau tidak ada, cukup salah satu kata."""
    words = [f"%{w}%" for w in (query or "").split()[:6]] or ["%"]
    hay = "(nama_file || ' ' || COALESCE(deskripsi,'') || ' ' || COALESCE(keterangan,'') || ' ' || COALESCE(extracted_text,''))"
    for mode in ("ALL", "ANY"):
        rows = db.many(f"SELECT {COLS}, (thumb <> '') AS punya_thumb FROM arsip_file WHERE {MILIK} AND {hay} ILIKE {mode}(%s) "
                       "ORDER BY id DESC LIMIT %s", (user_id, words, limit))
        if rows or len(words) < 2:
            break
    return rows


def search_text(user_id, query, limit=5):
    return [{"id": r["id"], "nama_file": r["nama_file"], "deskripsi": r["deskripsi"], "diunggah": r["created_at"],
             "isi": (get(r["id"])["extracted_text"] or "")[:3000]}
            for r in mine(user_id, query, limit)]


def drop(file_id):
    db.execute("DELETE FROM arsip_file WHERE id=%s", (file_id,))


def of_user(user_id):
    return db.many(f"SELECT {COLS}, file_ref FROM arsip_file WHERE user_id=%s", (user_id,))


def audit(guild_ids=None):
    """Admin: semua file. Owner server: hanya file yang dikirim di servernya."""
    cols = ", ".join("a." + c for c in COLS.split(", "))
    where, params = "a.status='ready'", []
    if guild_ids is not None:
        where += " AND a.guild_id = ANY(%s) AND a.source = 'discord_chat' AND NOT a.is_deleted"
        params.append(list(guild_ids))
    return db.many(f"SELECT {cols}, u.display_name AS pengunggah FROM arsip_file a "
                   f"LEFT JOIN users u ON u.id = a.user_id WHERE {where} ORDER BY a.id DESC LIMIT 500", params)


def set_thumb(file_id, thumb):
    db.execute("UPDATE arsip_file SET thumb=%s WHERE id=%s", (thumb, file_id))


def thumbs(user_id, ids: list):
    return db.many(f"SELECT id, thumb, LEFT(extracted_text, 500) AS cuplikan FROM arsip_file "
                   f"WHERE {MILIK} AND id = ANY(%s)", (user_id, ids))
