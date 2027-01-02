"""Keuangan, tugas, memori, pengetahuan, riwayat chat, profil, audit. Semua terisolasi per akun."""
from app.models import db


# ---- keuangan ----
def add_transaction(user_id, keterangan, nominal, kategori="Lainnya", waktu=None, jenis="keluar"):
    nominal = int(nominal)
    jenis = (jenis or "keluar").lower()
    if not str(keterangan).strip() or not 0 < nominal < 10**13:
        raise ValueError("Keterangan dan nominal wajib diisi dengan benar.")
    if jenis not in ("masuk", "keluar"):
        raise ValueError("Jenis harus pemasukan atau pengeluaran.")
    return db.one("INSERT INTO transaksi (user_id, keterangan, nominal, kategori, waktu, jenis) "
                  "VALUES (%s,%s,%s,%s,COALESCE(%s, now()),%s) "
                  "RETURNING id, keterangan, nominal, kategori, waktu, jenis",
                  (user_id, str(keterangan).strip()[:300], nominal,
                   (str(kategori or "").strip() or "Lainnya")[:50], waktu, jenis))


def transactions(user_id, limit=200):
    return db.many("SELECT id, keterangan, nominal, kategori, waktu, jenis FROM transaksi WHERE user_id=%s "
                   "ORDER BY waktu DESC, id DESC LIMIT %s", (user_id, limit))


def update_transaction(user_id, item_id, keterangan=None, nominal=None, kategori=None, jenis=None, waktu=None):
    """Hanya kolom yang diisi yang berubah. None kalau datanya bukan milik pengguna."""
    if nominal not in (None, ""):
        nominal = int(nominal)
        if not 0 < nominal < 10**13:
            raise ValueError("Nominal tidak valid.")
    else:
        nominal = None
    jenis = (jenis or "").lower() or None
    if jenis and jenis not in ("masuk", "keluar"):
        raise ValueError("Jenis harus pemasukan atau pengeluaran.")
    keterangan = str(keterangan).strip()[:300] or None if keterangan is not None else None
    kategori = str(kategori).strip()[:50] or None if kategori is not None else None
    return db.one("UPDATE transaksi SET keterangan=COALESCE(%s,keterangan), nominal=COALESCE(%s,nominal), "
                  "kategori=COALESCE(%s,kategori), jenis=COALESCE(%s,jenis), waktu=COALESCE(%s,waktu) "
                  "WHERE id=%s AND user_id=%s RETURNING id, keterangan, nominal, kategori, waktu, jenis",
                  (keterangan, nominal, kategori, jenis, waktu, item_id, user_id))


def find_transactions(user_id, query="", since=None, until=None, limit=50, offset=0):
    words = [f"%{w}%" for w in (query or "").split()[:6]] or ["%"]
    return db.many("SELECT id, keterangan, nominal, kategori, waktu, jenis FROM transaksi WHERE user_id=%s "
                   "AND (keterangan || ' ' || kategori) ILIKE ANY(%s) "
                   "AND (%s::timestamptz IS NULL OR waktu >= %s) AND (%s::timestamptz IS NULL OR waktu <= %s) "
                   "ORDER BY waktu DESC, id DESC LIMIT %s OFFSET %s",
                   (user_id, words, since, since, until, until, limit, offset))


def transaction_stats(user_id, query="", since=None, until=None):
    """Jumlah dan total dihitung database, mencakup semua baris."""
    words = [f"%{w}%" for w in (query or "").split()[:6]] or ["%"]
    return db.many("SELECT jenis, kategori, COUNT(*)::int AS jumlah, SUM(nominal)::bigint AS total FROM transaksi "
                   "WHERE user_id=%s AND (keterangan || ' ' || kategori) ILIKE ANY(%s) "
                   "AND (%s::timestamptz IS NULL OR waktu >= %s) AND (%s::timestamptz IS NULL OR waktu <= %s) "
                   "GROUP BY 1,2 ORDER BY 4 DESC", (user_id, words, since, since, until, until))


def all_transactions(user_id):
    return db.many("SELECT keterangan, nominal, kategori, waktu, jenis FROM transaksi WHERE user_id=%s "
                   "ORDER BY waktu, id", (user_id,))


def delete_transaction(user_id, item_id) -> bool:
    return db.execute("DELETE FROM transaksi WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def finance_summary(user_id, tz="Asia/Jakarta"):
    """Satu query: total per bulan, jenis, dan kategori. Sisanya dihitung di sini."""
    rows = db.many("SELECT to_char(waktu AT TIME ZONE %s, 'YYYY-MM') AS bulan, jenis, kategori, "
                   "SUM(nominal)::bigint AS total, "
                   "to_char(now() AT TIME ZONE %s, 'YYYY-MM') AS sekarang "
                   "FROM transaksi WHERE user_id=%s GROUP BY 1,2,3", (tz, tz, user_id))
    month = {"masuk": 0, "keluar": 0}
    months, cats, saldo = {}, {}, 0
    for row in rows:
        total, jenis = int(row["total"]), row["jenis"]
        saldo += total if jenis == "masuk" else -total
        months.setdefault(row["bulan"], {"masuk": 0, "keluar": 0})[jenis] += total
        if row["bulan"] == row["sekarang"]:
            month[jenis] += total
            if jenis == "keluar":
                cats[row["kategori"]] = cats.get(row["kategori"], 0) + total
    return {"bulan_ini": month["keluar"], "masuk_bulan_ini": month["masuk"], "saldo": saldo,
            "kategori": [{"kategori": k, "total": v} for k, v in sorted(cats.items(), key=lambda x: -x[1])],
            "per_bulan": [{"bulan": k, **months[k]} for k in sorted(months)[-6:]]}


def counts(user_id) -> dict:
    return db.one("SELECT (SELECT COUNT(*) FROM arsip_file WHERE user_id=%s AND NOT is_deleted "
                  "AND NOT owner_removed AND status='ready') AS file, (SELECT COUNT(*) FROM pengetahuan WHERE user_id=%s "
                  "AND guild_id='') AS catatan", (user_id, user_id))


# ---- tugas ----
def add_task(user_id, judul, deadline_at=None, deskripsi=""):
    if not str(judul).strip():
        raise ValueError("Judul tugas wajib diisi.")
    return db.one("INSERT INTO tugas (user_id, judul, deskripsi, deadline, deadline_at) "
                  "VALUES (%s,%s,%s,'Belum ditentukan',%s) RETURNING id, judul, deskripsi, deadline, deadline_at, status, ingatkan",
                  (user_id, str(judul).strip()[:300], str(deskripsi)[:2000], deadline_at))


def tasks(user_id, status=None, limit=200, offset=0):
    return db.many("SELECT id, judul, deskripsi, deadline, deadline_at, status, ingatkan FROM tugas WHERE user_id=%s "
                   "AND (%s::text IS NULL OR status = %s) "
                   "ORDER BY (status='selesai'), deadline_at NULLS LAST, id DESC LIMIT %s OFFSET %s",
                   (user_id, status, status, limit, offset))


def set_task_done(user_id, item_id) -> bool:
    return db.execute("UPDATE tugas SET status='selesai' WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def update_task(user_id, item_id, judul=None, deskripsi=None, deadline_at=None, status=None,
                clear_deadline=False):
    if status and status not in ("pending", "selesai"):
        raise ValueError("Status tidak dikenal.")
    if judul is not None and not str(judul).strip():
        raise ValueError("Judul tugas wajib diisi.")
    return db.one("UPDATE tugas SET judul=COALESCE(%s,judul), deskripsi=COALESCE(%s,deskripsi), "
                  "status=COALESCE(%s,status), deadline_at=CASE WHEN %s THEN NULL ELSE COALESCE(%s,deadline_at) END, "
                  "deadline=CASE WHEN %s OR %s::timestamptz IS NOT NULL THEN 'Belum ditentukan' ELSE deadline END "
                  "WHERE id=%s AND user_id=%s RETURNING id, judul, deskripsi, deadline, deadline_at, status, ingatkan",
                  (None if judul is None else str(judul).strip()[:300],
                   None if deskripsi is None else str(deskripsi)[:2000], status or None, clear_deadline, deadline_at,
                   clear_deadline, deadline_at, item_id, user_id))


def set_task_reminder(user_id, item_id, value):
    db.execute("UPDATE tugas SET ingatkan=%s WHERE id=%s AND user_id=%s", (value, item_id, user_id))


def delete_task(user_id, item_id) -> bool:
    return db.execute("DELETE FROM tugas WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


# ---- memori permanen (admin) ----
def memories():
    return db.many("SELECT id, kategori, isi FROM memori ORDER BY id DESC LIMIT 100")


def add_memory(isi, kategori="Pribadi"):
    if not str(isi).strip():
        raise ValueError("Isi memori kosong.")
    return db.one("INSERT INTO memori (kategori, isi) VALUES (%s,%s) RETURNING id, kategori, isi",
                  (kategori[:50], str(isi)[:2000]))


def delete_memory(item_id) -> bool:
    return db.execute("DELETE FROM memori WHERE id=%s", (item_id,)) > 0


# ---- catatan pribadi (guild_id kosong) ----
def notes(user_id, query=""):
    """Semua kata cocok dulu; kalau tidak ada, cukup salah satu kata."""
    words = [f"%{w}%" for w in (query or "").split()[:6]] or ["%"]
    for mode in ("ALL", "ANY"):
        rows = db.many("SELECT id, topik, isi, created_at FROM pengetahuan WHERE user_id=%s AND guild_id='' "
                       f"AND (topik || ' ' || isi) ILIKE {mode}(%s) ORDER BY id DESC LIMIT 100", (user_id, words))
        if rows or len(words) < 2:
            break
    return rows


def note(user_id, item_id):
    return db.one("SELECT id, topik, isi, created_at FROM pengetahuan WHERE id=%s AND user_id=%s AND guild_id=''",
                  (item_id, user_id))


def add_note(user_id, topik, isi):
    if not str(topik).strip() or not str(isi).strip():
        raise ValueError("Judul dan isi catatan wajib diisi.")
    return db.one("INSERT INTO pengetahuan (user_id, topik, isi) VALUES (%s,%s,%s) "
                  "RETURNING id, topik, isi, created_at", (user_id, topik[:150], str(isi)[:20000]))


def update_note(user_id, item_id, topik=None, isi=None):
    for value in (topik, isi):
        if value is not None and not str(value).strip():
            raise ValueError("Judul dan isi catatan wajib diisi.")
    return db.one("UPDATE pengetahuan SET topik=COALESCE(%s,topik), isi=COALESCE(%s,isi) "
                  "WHERE id=%s AND user_id=%s AND guild_id='' RETURNING id, topik, isi, created_at",
                  (None if topik is None else str(topik)[:150], None if isi is None else str(isi)[:20000],
                   item_id, user_id))


def delete_note(user_id, item_id) -> bool:
    return db.execute("DELETE FROM pengetahuan WHERE id=%s AND user_id=%s AND guild_id=''", (item_id, user_id)) > 0


# ---- konteks server (hanya bisa bertambah dari Discord) ----
def add_server_note(guild_id, author_id, author_name, topik, isi):
    return db.one("INSERT INTO pengetahuan (guild_id, author_discord_id, author_discord_name, topik, isi, sumber) "
                  "VALUES (%s,%s,%s,%s,%s,'Discord') RETURNING id", (str(guild_id), str(author_id),
                  author_name[:100], topik[:150], isi[:4000]))


def save_message(guild_id, channel_id, message_id, author_id, author_name, content, sent_at=None) -> bool:
    return db.execute("INSERT INTO guild_messages (message_id, guild_id, channel_id, author_id, author_name, content, created_at) "
                      "VALUES (%s,%s,%s,%s,%s,%s,COALESCE(%s::timestamptz, now())) ON CONFLICT (message_id) DO NOTHING",
                      (str(message_id), str(guild_id), str(channel_id), str(author_id), author_name[:100],
                       content[:4000], sent_at)) > 0


def server_context(guild_ids: list, query: str = "", limit: int = 40):
    """Catatan, obrolan, dan isi file dari server yang boleh diakses pengguna."""
    if not guild_ids:
        return []
    words = [w for w in query.lower().split() if len(w) > 2][:6]
    patterns = [f"%{w}%" for w in words] or ["%"]
    return db.many("""
      SELECT * FROM (
        SELECT 'catatan:' || id AS ref, guild_id, author_discord_name AS penulis, topik || ': ' || isi AS teks,
               created_at AT TIME ZONE 'UTC' AS waktu FROM pengetahuan WHERE guild_id = ANY(%s)
        UNION ALL
        SELECT 'pesan:' || message_id, guild_id, author_name, content, created_at
          FROM guild_messages WHERE guild_id = ANY(%s)
        UNION ALL
        SELECT 'file:' || a.id, a.guild_id, u.display_name, a.nama_file || ': ' || COALESCE(NULLIF(a.deskripsi,'') || ' | ','') || left(a.extracted_text, 1500),
               a.created_at AT TIME ZONE 'UTC' FROM arsip_file a JOIN users u ON u.id = a.user_id
         WHERE a.guild_id = ANY(%s) AND a.source = 'discord_chat' AND NOT a.is_deleted AND a.status = 'ready'
      ) t WHERE teks ILIKE ANY(%s) ORDER BY waktu DESC LIMIT %s
    """, (list(guild_ids), list(guild_ids), list(guild_ids), patterns, limit))


def delete_server_item(guild_ids, ref: str) -> bool:
    kind, _, key = ref.partition(":")
    if kind == "catatan" and key.isdigit():
        return db.execute("DELETE FROM pengetahuan WHERE id=%s AND guild_id = ANY(%s)", (int(key), list(guild_ids))) > 0
    if kind == "pesan":
        return db.execute("DELETE FROM guild_messages WHERE message_id=%s AND guild_id = ANY(%s)",
                          (key, list(guild_ids))) > 0
    return False


def server_file(guild_ids, file_id):
    return db.one("SELECT a.id, u.deleted_at IS NOT NULL AS tanpa_pemilik FROM arsip_file a "
                  "LEFT JOIN users u ON u.id = a.user_id WHERE a.id=%s AND a.guild_id = ANY(%s)",
                  (file_id, list(guild_ids)))


def detach_server_file(file_id):
    db.execute("UPDATE arsip_file SET guild_id='' WHERE id=%s", (file_id,))


def all_guild_ids() -> list:
    return [r["guild_id"] for r in db.many("SELECT DISTINCT guild_id FROM user_discord_guilds")]


# ---- riwayat chat ----
def history(key, limit=40):
    rows = db.many("SELECT role, username, pesan, created_at FROM riwayat_chat WHERE channel_key=%s "
                   "ORDER BY id DESC LIMIT %s", (key, limit))
    return rows[::-1]


def add_history(key, role, pesan, username="", user_id=""):
    db.execute("INSERT INTO riwayat_chat (channel_key, role, pesan, username, user_id) VALUES (%s,%s,%s,%s,%s)",
               (key, role, pesan[:8000], username[:100], str(user_id)))


def clear_history(key):
    db.execute("DELETE FROM riwayat_chat WHERE channel_key=%s", (key,))
    db.execute("DELETE FROM chat_summaries WHERE channel_key=%s", (key,))


def summary(key) -> dict:
    return db.one("SELECT ringkasan, upto_id FROM chat_summaries WHERE channel_key=%s", (key,)) or {
        "ringkasan": "", "upto_id": 0}


def save_summary(key, text, upto_id):
    db.execute("INSERT INTO chat_summaries (channel_key, ringkasan, upto_id) VALUES (%s,%s,%s) ON CONFLICT "
               "(channel_key) DO UPDATE SET ringkasan=EXCLUDED.ringkasan, upto_id=EXCLUDED.upto_id",
               (key, text, upto_id))


def unsummarized(key, after_id) -> int:
    return db.one("SELECT COUNT(*)::int AS n FROM riwayat_chat WHERE channel_key=%s AND id > %s",
                  (key, after_id))["n"]


def oldest(key, after_id, limit):
    return db.many("SELECT id, role, username, pesan, created_at FROM riwayat_chat WHERE channel_key=%s "
                   "AND id > %s ORDER BY id LIMIT %s", (key, after_id, limit))


def channel_messages(channel_id, skip_id="", limit=40):
    rows = db.many("SELECT author_name, content, created_at FROM guild_messages WHERE channel_id=%s "
                   "AND message_id <> %s ORDER BY created_at DESC LIMIT %s", (str(channel_id), str(skip_id), limit))
    return rows[::-1]


# ---- profil ----
def profile(account_id):
    return db.many("SELECT id, kategori, fakta FROM profil_user WHERE account_id=%s ORDER BY id DESC LIMIT 25",
                   (account_id,))


def add_profile(account_id, fakta, kategori="Umum", username=""):
    db.execute("INSERT INTO profil_user (platform, user_id, account_id, username, kategori, fakta) "
               "VALUES ('akun',%s,%s,%s,%s,%s)",
               (str(account_id), account_id, username[:100], kategori[:50], fakta[:1000]))


def delete_profile(account_id, item_id) -> bool:
    return db.execute("DELETE FROM profil_user WHERE id=%s AND account_id=%s", (item_id, account_id)) > 0


# ---- keamanan ----
def audit(user_id, action, detail=""):
    db.execute("INSERT INTO audit_log (user_id, action, detail) VALUES (%s,%s,%s)", (user_id, action, detail[:300]))


def audit_list(limit=200):
    return db.many("SELECT a.action, a.detail, a.created_at, u.display_name FROM audit_log a "
                   "LEFT JOIN users u ON u.id = a.user_id ORDER BY a.id DESC LIMIT %s", (limit,))


def allow(key: str, limit: int, seconds: int) -> bool:
    """Rate limit sederhana berbasis database (serverless tidak punya memori bersama)."""
    db.execute("DELETE FROM rate_hits WHERE key=%s AND at < now() - make_interval(secs => %s)", (key, seconds))
    row = db.one("SELECT COUNT(*)::int AS n FROM rate_hits WHERE key=%s", (key,))
    if row["n"] >= limit:
        return False
    db.execute("INSERT INTO rate_hits (key) VALUES (%s)", (key,))
    return True


def setting(key, default=""):
    row = db.one("SELECT value FROM app_settings WHERE key=%s", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    db.execute("INSERT INTO app_settings (key, value) VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
               (key, str(value)))
