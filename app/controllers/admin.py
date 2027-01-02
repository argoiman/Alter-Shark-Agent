"""Khusus admin (status, batas pakai, pengumuman) dan ekspor data milik sendiri."""
from app.controllers.base import not_found
from app.models import files, planner, records, rooms, users
from app.services import ops, reminders, timeutil


def status(ctx):
    data = ops.status()
    tz = ctx.user["timezone"] or "Asia/Jakarta"
    data["galat"] = [{**g, "waktu_label": timeutil.format_waktu(g["created_at"], tz)} for g in data["galat"]]
    return data


def usage(ctx):
    return ops.usage()


def set_limit(ctx):
    """id 0 = batas bawaan semua pengguna. Nilai kosong = ikut bawaan."""
    raw = str(ctx.data.get("batas", "")).strip()
    if raw and not (raw.isdigit() and int(raw) <= 100000):
        raise ValueError("Batas harus angka 0 sampai 100000.")
    target = ctx.params["id"]
    if not target:
        if not raw:
            raise ValueError("Batas bawaan wajib diisi.")
        records.set_setting("batas_harian", raw)
    else:
        if not users.get(target):
            not_found()
        users.set_limit(target, int(raw) if raw else None)
    records.audit(ctx.user["id"], "ubah_batas", f"{target}:{raw or 'bawaan'}")
    return {"ok": True}


def announce(ctx):
    text = ctx.text("teks", 1200)
    if not text:
        raise ValueError("Isi pengumuman kosong.")
    people = [u for u in users.listing() if u["is_active"]]
    message = f"📢 Pengumuman:\n{text}"
    use_dm = bool(ctx.data.get("dm"))
    for index, user in enumerate(people):
        if use_dm and index < 40:             # batasi supaya request tidak kehabisan waktu
            reminders.deliver(user, message)
        else:
            planner.notify(user["id"], message)
    records.audit(ctx.user["id"], "pengumuman", text[:100])
    return {"penerima": len(people)}


def export(ctx):
    """Semua data milik pengguna yang sedang login. Data pribadi orang lain tidak pernah ikut."""
    uid, tz = ctx.user["id"], ctx.user["timezone"] or "Asia/Jakarta"
    if not records.allow(f"ekspor:{uid}", 5, 300):
        from app.controllers.base import HttpError
        raise HttpError(429, "Tunggu beberapa menit sebelum ekspor lagi.")
    data = {
        "dibuat": timeutil.format_waktu(timeutil.sekarang(tz), tz),
        "akun": {k: ctx.user[k] for k in ("username", "email", "discord_username", "display_name", "timezone")},
        "transaksi": records.all_transactions(uid), "tugas": records.tasks(uid, limit=10000),
        "catatan": records.notes(uid), "fakta_profil": records.profile(uid),
        "ruang_obrolan": [{"nama": r["name"], "riwayat": records.history(rooms.key(r), 2000)}
                          for r in rooms.listing(uid)],
        "file": [{k: r[k] for k in ("id", "nama_file", "deskripsi", "ukuran_kb", "created_at")}
                 for r in files.mine(uid, limit=2000)],
        **planner.export(uid),
    }
    if ctx.user["role"] == "admin":
        data["daftar_pengguna"] = users.listing()
        data["memori"] = records.memories()
    records.audit(uid, "ekspor_data")
    return data
