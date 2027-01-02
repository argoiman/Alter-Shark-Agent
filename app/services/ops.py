"""Urusan pengelolaan: batas pakai AI, catatan error, dan status layanan."""
from app import config
from app.models import db, records
from app.services import timeutil

DEFAULT_LIMIT = 100


def daily_limit(user_id: int) -> int:
    row = db.one("SELECT batas_harian FROM users WHERE id=%s", (user_id,))
    if row and row["batas_harian"] is not None:
        return row["batas_harian"]
    return int(records.setting("batas_harian") or DEFAULT_LIMIT)


def consume(user: dict) -> bool:
    """Hitung satu permintaan AI. False kalau jatah hari ini habis. Admin tidak dibatasi."""
    today = timeutil.sekarang(user.get("timezone") or "Asia/Jakarta").date()
    used = db.one("INSERT INTO pemakaian (user_id, tanggal, jumlah) VALUES (%s,%s,1) ON CONFLICT (user_id, tanggal) "
                  "DO UPDATE SET jumlah = pemakaian.jumlah + 1 RETURNING jumlah", (user["id"], today))["jumlah"]
    return user.get("role") == "admin" or used <= daily_limit(user["id"])


def usage() -> dict:
    rows = db.many("SELECT user_id, SUM(jumlah)::int AS total, "
                   "SUM(jumlah) FILTER (WHERE tanggal >= (now() AT TIME ZONE 'Asia/Jakarta')::date)::int AS hari_ini "
                   "FROM pemakaian GROUP BY user_id")
    limits = {r["id"]: r["batas_harian"] for r in db.many("SELECT id, batas_harian FROM users")}
    return {"pakai": {r["user_id"]: {"hari_ini": r["hari_ini"] or 0, "total": r["total"]} for r in rows},
            "batas": limits, "batas_umum": int(records.setting("batas_harian") or DEFAULT_LIMIT)}


def report(where: str, error: Exception):
    """Catat error server dan kabari admin paling sering 10 menit sekali. Tidak pernah melempar."""
    try:
        db.execute("INSERT INTO galat (tempat, pesan) VALUES (%s,%s)",
                   (where[:120], f"{type(error).__name__}: {error}"[:500]))
        db.execute("DELETE FROM galat WHERE id <= (SELECT MAX(id) FROM galat) - 100")
        chat_id = config.env("TELEGRAM_ADMIN_ID") or records.setting("telegram_admin_id")
        if chat_id and records.allow("notif:galat", 1, 600):
            from app.services import telegram_bot
            telegram_bot.send(chat_id, f"Ada error di {where} ({type(error).__name__}). Detailnya di halaman Status.")
    except Exception as e:
        print(f"[galat] {type(e).__name__}")


def status() -> dict:
    from app.services import discord_api, llm, telegram_bot

    def probe(call):
        try:
            return "ok" if call() else "gagal"
        except Exception as e:
            return f"gagal ({type(e).__name__})"

    names = [str(p[0] if isinstance(p, (tuple, list)) else p.get("name", "?")) for p in llm.available()]
    checks = {
        "Database": probe(lambda: db.one("SELECT 1 AS x")),
        "Model AI": ", ".join(names) or "belum ada API key",
        "Bot Discord": probe(lambda: discord_api.call("GET", "/users/@me").get("id")),
        "Bot Telegram": probe(lambda: telegram_bot._call("getMe").get("ok")),
        "Pengingat (QStash)": "terpasang" if config.env("QSTASH_TOKEN") else "QSTASH_TOKEN belum diisi",
        "Jadwal harian": "terpasang" if config.env("CRON_SECRET") else "CRON_SECRET belum diisi",
        "Penyimpanan file": "terpasang" if config.env("STORAGE_TARGET") else "belum diisi",
        "Google Sheets": "terpasang" if config.env("GOOGLE_SERVICE_ACCOUNT_JSON") else "belum diisi",
    }
    counts = db.one("SELECT (SELECT COUNT(*) FROM users WHERE deleted_at IS NULL) AS pengguna, "
                    "(SELECT COUNT(*) FROM arsip_file) AS file, (SELECT COUNT(*) FROM pengingat WHERE aktif) AS pengingat")
    errors = db.many("SELECT tempat, pesan, created_at FROM galat ORDER BY id DESC LIMIT 20")
    return {"cek": checks, "jumlah": counts, "galat": errors}
