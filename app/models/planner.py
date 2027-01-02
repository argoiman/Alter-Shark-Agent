"""Pengingat, jadwal kuliah, anggaran, utang, dan kotak pemberitahuan."""
from app.models import db

_R = "id, user_id, judul, waktu, ulang, sumber, ref_id, aktif, tanggal"


# ---- pengingat ----
def add_reminder(user_id, judul, waktu, ulang="sekali", sumber="manual", ref_id=None, tanggal=None):
    return db.one(f"INSERT INTO pengingat (user_id, judul, waktu, ulang, sumber, ref_id, tanggal) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                  f"RETURNING {_R}", (user_id, str(judul).strip()[:300], waktu, ulang, sumber, ref_id, tanggal))


def reminders(user_id):
    return db.many(f"SELECT {_R} FROM pengingat WHERE user_id=%s AND aktif ORDER BY waktu LIMIT 200", (user_id,))


def reminder(user_id, item_id):
    return db.one(f"SELECT {_R} FROM pengingat WHERE id=%s AND user_id=%s", (item_id, user_id))


def delete_reminder(user_id, item_id) -> bool:
    return db.execute("DELETE FROM pengingat WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def drop_source(user_id, sumber, ref_id):
    db.execute("DELETE FROM pengingat WHERE user_id=%s AND sumber=%s AND ref_id=%s", (user_id, sumber, ref_id))


def due(limit=50):
    return db.many(f"SELECT {_R} FROM pengingat WHERE aktif AND waktu <= now() + interval '45 seconds' "
                   "ORDER BY waktu LIMIT %s", (limit,))


def claim(row, next_time) -> bool:
    """Ambil satu pengingat jatuh tempo; hanya satu proses yang berhasil, jadi tidak terkirim dua kali."""
    return db.execute("UPDATE pengingat SET waktu=COALESCE(%s, waktu), aktif=%s, dijadwalkan=FALSE "
                      "WHERE id=%s AND waktu=%s AND aktif",
                      (next_time, next_time is not None, row["id"], row["waktu"])) > 0


def unscheduled(days=7):
    return db.many(f"SELECT {_R} FROM pengingat WHERE aktif AND NOT dijadwalkan "
                   "AND waktu <= now() + make_interval(days => %s) ORDER BY waktu LIMIT 300", (days,))


def mark_scheduled(item_id):
    db.execute("UPDATE pengingat SET dijadwalkan=TRUE WHERE id=%s", (item_id,))


# ---- pemberitahuan web ----
def notify(user_id, teks):
    db.execute("INSERT INTO notifikasi (user_id, teks) VALUES (%s,%s)", (user_id, teks[:1500]))
    db.execute("DELETE FROM notifikasi WHERE user_id=%s AND id NOT IN "
               "(SELECT id FROM notifikasi WHERE user_id=%s ORDER BY id DESC LIMIT 50)", (user_id, user_id))


def inbox(user_id):
    return db.many("SELECT id, teks, dibaca, created_at FROM notifikasi WHERE user_id=%s ORDER BY id DESC LIMIT 30",
                   (user_id,))


def mark_read(user_id):
    db.execute("UPDATE notifikasi SET dibaca=TRUE WHERE user_id=%s", (user_id,))


# ---- jadwal kuliah ----
_J = "id, hari, to_char(mulai,'HH24:MI') AS mulai, to_char(selesai,'HH24:MI') AS selesai, matkul, ruang, ingatkan"


def classes(user_id, day=None):
    return db.many(f"SELECT {_J} FROM jadwal WHERE user_id=%s AND (%s::int IS NULL OR hari=%s) "
                   "ORDER BY hari, jadwal.mulai", (user_id, day, day))


def add_class(user_id, hari, mulai, selesai, matkul, ruang, ingatkan):
    return db.one(f"INSERT INTO jadwal (user_id, hari, mulai, selesai, matkul, ruang, ingatkan) "
                  f"VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {_J}",
                  (user_id, hari, mulai, selesai, matkul[:120], ruang[:60], ingatkan))


def delete_class(user_id, item_id) -> bool:
    return db.execute("DELETE FROM jadwal WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


# ---- anggaran ----
def budgets(user_id):
    return db.many("SELECT kategori, batas, peringatan FROM anggaran WHERE user_id=%s ORDER BY kategori", (user_id,))


def set_budget(user_id, kategori, batas):
    if batas <= 0:
        db.execute("DELETE FROM anggaran WHERE user_id=%s AND LOWER(kategori)=LOWER(%s)", (user_id, kategori))
        return
    db.execute("DELETE FROM anggaran WHERE user_id=%s AND LOWER(kategori)=LOWER(%s)", (user_id, kategori))
    db.execute("INSERT INTO anggaran (user_id, kategori, batas) VALUES (%s,%s,%s)", (user_id, kategori[:50], batas))


def mark_warned(user_id, kategori, value):
    db.execute("UPDATE anggaran SET peringatan=%s WHERE user_id=%s AND kategori=%s", (value, user_id, kategori))


def spent_by_category(user_id, since):
    return db.many("SELECT LOWER(kategori) AS kategori, SUM(nominal)::bigint AS total FROM transaksi "
                   "WHERE user_id=%s AND jenis='keluar' AND waktu >= %s GROUP BY 1", (user_id, since))


# ---- utang ----
_U = "id, nama, nominal, arah, keterangan, jatuh_tempo, lunas"


def debts(user_id, include_paid=False):
    return db.many(f"SELECT {_U} FROM utang WHERE user_id=%s AND (%s OR NOT lunas) "
                   "ORDER BY lunas, jatuh_tempo NULLS LAST, id DESC LIMIT 200", (user_id, include_paid))


def add_debt(user_id, nama, nominal, arah, keterangan, jatuh_tempo):
    return db.one(f"INSERT INTO utang (user_id, nama, nominal, arah, keterangan, jatuh_tempo) "
                  f"VALUES (%s,%s,%s,%s,%s,%s) RETURNING {_U}",
                  (user_id, nama[:80], nominal, arah, keterangan[:300], jatuh_tempo))


def pay_debt(user_id, item_id) -> bool:
    return db.execute("UPDATE utang SET lunas=TRUE WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def delete_debt(user_id, item_id) -> bool:
    return db.execute("DELETE FROM utang WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def export(user_id) -> dict:
    return {"pengingat": db.many(f"SELECT {_R} FROM pengingat WHERE user_id=%s", (user_id,)),
            "jadwal": classes(user_id), "anggaran": budgets(user_id), "utang": debts(user_id, True)}
