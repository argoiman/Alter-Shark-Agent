from app.models import db

COLS = ("id, user_id, nama_file, tipe_file, ukuran_kb, mime, source, guild_id, status, is_deleted, "
        "keterangan, created_at")


def create(user_id, name, kind, size, mime, source, guild_id="", status="ready", note=""):
    return db.one("INSERT INTO arsip_file (user_id, nama_file, tipe_file, ukuran_kb, mime, source, guild_id, "
                  "status, keterangan) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING " + COLS,
                  (user_id, name[:200], kind, max(1, size // 1024), mime[:120], source, guild_id, status, note[:500]))


def get(file_id):
    return db.one(f"SELECT {COLS}, file_ref, extracted_text FROM arsip_file WHERE id=%s", (file_id,))


def add_part(file_id, seq, ref, size):
    db.execute("INSERT INTO file_parts (file_id, seq, file_ref, size) VALUES (%s,%s,%s,%s) "
               "ON CONFLICT (file_id, seq) DO UPDATE SET file_ref=EXCLUDED.file_ref, size=EXCLUDED.size",
               (file_id, seq, ref, size))


def parts(file_id):
    return db.many("SELECT seq, file_ref, size FROM file_parts WHERE file_id=%s ORDER BY seq", (file_id,))


def finish(file_id, text, size):
    db.execute("UPDATE arsip_file SET status='ready', extracted_text=%s, ukuran_kb=%s WHERE id=%s",
               (text, max(1, size // 1024), file_id))


def mine(user_id, query="", limit=100):
    like = f"%{query}%"
    return db.many(f"SELECT {COLS} FROM arsip_file WHERE user_id=%s AND NOT is_deleted AND status='ready' "
                   "AND (nama_file ILIKE %s OR keterangan ILIKE %s OR extracted_text ILIKE %s) "
                   "ORDER BY id DESC LIMIT %s", (user_id, like, like, like, limit))


def search_text(user_id, query, limit=5):
    return [{"id": r["id"], "nama_file": r["nama_file"], "isi": (get(r["id"])["extracted_text"] or "")[:3000]}
            for r in mine(user_id, query, limit)]


def soft_delete(user_id, file_id) -> bool:
    """Hilang dari daftar dan konteks AI; berkas fisik tetap ada."""
    return db.execute("UPDATE arsip_file SET is_deleted=TRUE, deleted_at=now() "
                      "WHERE id=%s AND user_id=%s AND NOT is_deleted", (file_id, user_id)) > 0


def audit(guild_ids=None):
    """Admin: semua file. Owner server: hanya file yang dikirim di servernya."""
    cols = ", ".join("a." + c for c in COLS.split(", "))
    where, params = "a.status='ready'", []
    if guild_ids is not None:
        where += " AND a.guild_id = ANY(%s) AND a.source = 'discord_chat'"
        params.append(list(guild_ids))
    return db.many(f"SELECT {cols}, u.display_name AS pengunggah FROM arsip_file a "
                   f"LEFT JOIN users u ON u.id = a.user_id WHERE {where} ORDER BY a.id DESC LIMIT 500", params)
