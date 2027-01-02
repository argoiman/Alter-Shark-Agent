"""Daftar tool AI beserta eksekusinya. Mode publik tidak pernah melihat tool data pribadi."""
import json
import re

from app.models import files, records, rooms, users
from app.services import files_service, security, sheets_service, timeutil, web_page, web_search
from app import config


def _spec(name, desc, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}

PUBLIC = [
    _spec("cek_cuaca", "Cuaca dan prakiraan suatu kota.", {"lokasi": S}, ["lokasi"]),
    _spec("cari_web", "Cari informasi atau berita terbaru di internet.", {"query": S}, ["query"]),
    _spec("baca_halaman", "Baca isi sebuah halaman web (url dari pengguna atau dari hasil cari_web). Pakai ini "
          "kalau cuplikan pencarian belum cukup.", {"url": S}, ["url"]),
    _spec("cari_konteks_server", "Cari obrolan, catatan, dan file dari server Discord.", {"query": S}),
]

PRIVATE = [
    _spec("catat_transaksi", "Catat pemasukan atau pengeluaran. waktu format YYYY-MM-DDTHH:MM, kosongkan jika baru terjadi.",
          {"keterangan": S, "nominal": I, "kategori": S, "waktu": S,
           "jenis": {"type": "string", "enum": ["masuk", "keluar"]}}, ["keterangan", "nominal", "jenis"]),
    _spec("ringkasan_keuangan", "Saldo, ringkasan, dan daftar pemasukan serta pengeluaran pengguna."),
    _spec("tambah_tugas", "Tambah tugas/jadwal. deadline WAJIB format YYYY-MM-DDTHH:MM atau kosong.",
          {"judul": S, "deadline": S, "deskripsi": S}, ["judul"]),
    _spec("daftar_tugas", "Daftar tugas pengguna, 100 per halaman.", {"halaman": I}),
    _spec("selesaikan_tugas", "Tandai tugas selesai.", {"id": I}, ["id"]),
    _spec("simpan_catatan", "Simpan catatan atau materi pribadi.", {"topik": S, "isi": S}, ["topik", "isi"]),
    _spec("cari_catatan", "Cari catatan pribadi, 10 per halaman.", {"query": S, "halaman": I}),
    _spec("ingat_profil", "Ingat fakta atau preferensi tentang pengguna.", {"fakta": S, "kategori": S}, ["fakta"]),
    _spec("cari_file", "Cari file di vault milik pengguna beserta isinya.", {"query": S}),
    _spec("kirim_file", "Buat tautan unduh sementara untuk file milik pengguna.", {"id": I}, ["id"]),
    _spec("cari_riwayat", "Cari obrolan lama di semua ruang milik pengguna. dari/sampai format YYYY-MM-DD.",
          {"query": S, "dari": S, "sampai": S, "halaman": I}),
    _spec("cari_transaksi", "Cari transaksi (termasuk yang lama) untuk melihat, mengubah, atau menghapus.",
          {"query": S, "dari": S, "sampai": S, "halaman": I}),
    _spec("statistik_keuangan", "Total dan jumlah transaksi per kategori untuk rentang tanggal, mencakup semua data.",
          {"query": S, "dari": S, "sampai": S}),
    _spec("baca_catatan", "Baca isi lengkap satu catatan.", {"id": I}, ["id"]),
    _spec("baca_file", "Baca isi teks file di vault, per halaman.", {"id": I, "halaman": I}, ["id"]),
    _spec("ubah_nama_sheet", "Ganti nama sheet di daftar.", {"id": I, "nama": S}, ["id", "nama"]),
    _spec("ubah_transaksi", "Ubah transaksi. Isi hanya kolom yang berubah. waktu format YYYY-MM-DDTHH:MM.",
          {"id": I, "keterangan": S, "nominal": I, "kategori": S, "waktu": S,
           "jenis": {"type": "string", "enum": ["masuk", "keluar"]}}, ["id"]),
    _spec("hapus_transaksi", "Hapus transaksi. Butuh persetujuan pengguna.", {"id": I, "konfirmasi": B}, ["id"]),
    _spec("ubah_tugas", "Ubah tugas. Isi hanya kolom yang berubah. deadline format YYYY-MM-DDTHH:MM.",
          {"id": I, "judul": S, "deadline": S, "deskripsi": S,
           "status": {"type": "string", "enum": ["pending", "selesai"]}}, ["id"]),
    _spec("hapus_tugas", "Hapus tugas. Butuh persetujuan pengguna.", {"id": I, "konfirmasi": B}, ["id"]),
    _spec("ubah_catatan", "Ubah judul atau isi catatan pribadi.", {"id": I, "topik": S, "isi": S}, ["id"]),
    _spec("hapus_catatan", "Hapus catatan pribadi. Butuh persetujuan pengguna.", {"id": I, "konfirmasi": B}, ["id"]),
    _spec("ubah_file", "Ganti nama atau deskripsi file di vault.", {"id": I, "nama": S, "deskripsi": S}, ["id"]),
    _spec("hapus_file", "Hapus permanen file di vault. Butuh persetujuan pengguna.",
          {"id": I, "konfirmasi": B}, ["id"]),
    _spec("lupakan_profil", "Hapus fakta tentang pengguna yang pernah diingat.", {"id": I}, ["id"]),
    _spec("daftar_sheet", "Daftar Google Sheets yang sudah didaftarkan pengguna."),
    _spec("tambah_sheet", "Daftarkan link Google Sheets baru.", {"url": S, "nama": S}, ["url"]),
    _spec("baca_sheet", "Baca isi sheet. Pakai id dari daftar_sheet.", {"id": I, "tab": S}, ["id"]),
    _spec("tambah_baris_sheet", "Tambah satu baris di akhir tab.",
          {"id": I, "tab": S, "baris": {"type": "array", "items": S}}, ["id", "baris"]),
    _spec("ubah_sel_sheet", "Ubah satu atau banyak sel. Baca dulu sheet-nya untuk menentukan koordinat.",
          {"id": I, "tab": S, "perubahan": {"type": "array", "items": {"type": "object", "properties": {
              "sel": S, "nilai": S}, "required": ["sel", "nilai"]}}, "konfirmasi": B}, ["id", "perubahan"]),
    _spec("hapus_baris_sheet", "Hapus satu baris. Selalu butuh persetujuan pengguna.",
          {"id": I, "tab": S, "baris": I, "konfirmasi": B}, ["id", "baris"]),
]

ADMIN = [
    _spec("simpan_memori", "Simpan memori permanen admin.", {"isi": S, "kategori": S}, ["isi"]),
    _spec("hapus_memori", "Hapus memori permanen.", {"id": I}, ["id"]),
]

_SETUJU = re.compile(r"\b(ya|iya|yoi|y|lanjut|oke|ok|gas|yakin|setuju|konfirmasi|boleh)\b", re.I)


def specs(ctx: dict) -> list:
    if ctx["public"]:
        return PUBLIC
    return PUBLIC + PRIVATE + (ADMIN if ctx["user"]["role"] == "admin" else [])


def guild_scope(ctx) -> list:
    if ctx["public"]:
        return [ctx["guild_id"]] if ctx.get("guild_id") else []
    return [g["guild_id"] for g in users.guilds(ctx["user"]["id"])]


def _day(value, tz, end=False):
    if not value:
        return None
    return timeutil.parse_lokal(f"{str(value)[:10]}T{'23:59' if end else '00:00'}", tz)


def _when(rows, tz, field):
    return [{**r, field: timeutil.format_waktu(r[field], tz)} for r in rows]


def _skip(args, size) -> int:
    return (max(1, int(args.get("halaman") or 1)) - 1) * size


def _found(ok) -> dict:
    return {"status": "berhasil" if ok else "tidak ditemukan"}


_MINTA = {"status": "butuh_konfirmasi", "pesan": "Sebutkan data yang akan dihapus lalu minta persetujuan pengguna."}


def run(name: str, args: dict, ctx: dict) -> str:
    if name not in {t["function"]["name"] for t in specs(ctx)}:
        return json.dumps({"status": "gagal", "pesan": "Fitur itu tidak tersedia di sini."})
    try:
        result = _run(name, args, ctx)
    except (ValueError, KeyError, TypeError) as e:
        result = {"status": "gagal", "pesan": str(e)}
    except Exception as e:
        print(f"[tool {name}] {e}")
        result = {"status": "gagal", "pesan": "Layanan sedang bermasalah."}
    return json.dumps(result, ensure_ascii=False, default=str)[:24000]


def _run(name, a, ctx):
    if name == "cek_cuaca":
        return web_search.cek_cuaca(a["lokasi"])
    if name == "cari_web":
        found = web_search.cari_web(a["query"])
        ctx.setdefault("urls", set()).update(h.get("url", "") for h in found.get("hasil", []))
        return found
    if name == "baca_halaman":
        # hanya alamat yang berasal dari pengguna atau pencarian, supaya isi file tidak bisa menyuruh kirim data
        if a["url"] not in ctx.get("urls", set()):
            return {"status": "gagal", "pesan": "Hanya alamat dari pengguna atau dari hasil cari_web."}
        return web_page.read(a["url"])
    if name == "cari_konteks_server":
        tz = ctx["user"].get("timezone") or "Asia/Jakarta"
        return _when(records.server_context(guild_scope(ctx), a.get("query", "")), tz, "waktu")

    user, uid = ctx["user"], ctx["user"]["id"]
    tz = user.get("timezone") or "Asia/Jakarta"
    confirmed = bool(a.get("konfirmasi")) and bool(_SETUJU.search(ctx.get("message", "")))

    if name in ("tambah_tugas", "catat_transaksi"):
        jam = timeutil.jam_ambigu(ctx.get("message", ""))
        if jam and (a.get("deadline") or a.get("waktu")):
            return {"status": "butuh_konfirmasi",
                    "pesan": f"Tanyakan: jam {jam} itu pagi atau sore/malam? Jangan simpan dulu."}
    if name == "catat_transaksi":
        when = timeutil.parse_lokal(a["waktu"], tz) if a.get("waktu") else None
        row = records.add_transaction(uid, a["keterangan"], a["nominal"], a.get("kategori"), when,
                                      a.get("jenis"))
        row["waktu"] = timeutil.format_waktu(row["waktu"], tz)
        return row
    if name == "ringkasan_keuangan":
        rows = records.transactions(uid, 40)
        for r in rows:
            r["waktu"] = timeutil.format_waktu(r["waktu"], tz)
        return {"ringkasan": records.finance_summary(uid, tz), "terbaru": rows}
    if name == "cari_riwayat":
        rows = rooms.search(uid, a.get("query", ""), _day(a.get("dari"), tz), _day(a.get("sampai"), tz, True),
                            offset=_skip(a, 30))
        return [{"ruang": r["ruang"], "waktu": timeutil.format_waktu(r["created_at"], tz),
                 "dari": "pengguna" if r["role"] == "user" else "Alter Shark", "isi": r["pesan"][:600]} for r in rows]
    if name == "cari_transaksi":
        return _when(records.find_transactions(uid, a.get("query", ""), _day(a.get("dari"), tz),
                                               _day(a.get("sampai"), tz, True), offset=_skip(a, 50)), tz, "waktu")
    if name == "statistik_keuangan":
        return records.transaction_stats(uid, a.get("query", ""), _day(a.get("dari"), tz),
                                         _day(a.get("sampai"), tz, True))
    if name == "baca_catatan":
        row = records.note(uid, int(a["id"]))
        return _when([row], tz, "created_at")[0] if row else _found(False)
    if name == "baca_file":
        row = files.owned(uid, int(a["id"]))
        if not row:
            return {"status": "gagal", "pesan": "File yang dicari tidak ada."}
        text, start = row["extracted_text"] or "", _skip(a, 12000)
        return {"nama": row["nama_file"], "isi": text[start:start + 12000], "masih_ada_lanjutan": len(text) > start + 12000}
    if name == "ubah_nama_sheet":
        return sheets_service.rename(uid, a["id"], a["nama"]) or _found(False)
    if name == "ubah_transaksi":
        when = timeutil.parse_lokal(a["waktu"], tz) if a.get("waktu") else None
        row = records.update_transaction(uid, int(a["id"]), a.get("keterangan"), a.get("nominal"), a.get("kategori"),
                                         a.get("jenis"), when)
        return _when([row], tz, "waktu")[0] if row else _found(False)
    if name == "ubah_tugas":
        jam = timeutil.jam_ambigu(ctx.get("message", ""))
        if jam and a.get("deadline"):
            return {"status": "butuh_konfirmasi", "pesan": f"Tanyakan: jam {jam} itu pagi atau sore/malam?"}
        when = timeutil.parse_lokal(a["deadline"], tz) if a.get("deadline") else None
        row = records.update_task(uid, int(a["id"]), a.get("judul") or None, a.get("deskripsi"), when,
                                  a.get("status"))
        if not row:
            return _found(False)
        row["deadline"] = timeutil.format_waktu(row.pop("deadline_at"), tz) or row["deadline"]
        return row
    if name == "ubah_catatan":
        row = records.update_note(uid, int(a["id"]), a.get("topik") or None, a.get("isi") or None)
        return {"status": "berhasil", "topik": row["topik"]} if row else _found(False)
    if name in ("hapus_transaksi", "hapus_tugas", "hapus_catatan"):
        if not confirmed:
            return _MINTA
        remove = {"hapus_transaksi": records.delete_transaction, "hapus_tugas": records.delete_task,
                  "hapus_catatan": records.delete_note}[name]
        return _found(remove(uid, int(a["id"])))
    if name in ("ubah_file", "hapus_file"):
        row = files.owned(uid, int(a["id"]))
        if not row:
            return {"status": "gagal", "pesan": "File yang dicari tidak ada."}
        if name == "ubah_file":
            files_service.rename(row, a.get("nama") or None, a.get("deskripsi"))
            return {"status": "berhasil"}
        if not confirmed:
            return _MINTA
        records.audit(uid, "hapus_file", row["nama_file"])
        return {"status": "berhasil", "pesan": files_service.remove_own(row)}
    if name == "lupakan_profil":
        return _found(records.delete_profile(uid, int(a["id"])))
    if name == "tambah_tugas":
        when = timeutil.parse_lokal(a["deadline"], tz) if a.get("deadline") else None
        row = records.add_task(uid, a["judul"], when, a.get("deskripsi", ""))
        row["deadline"] = timeutil.format_waktu(row.pop("deadline_at"), tz) or "Belum ditentukan"
        return row
    if name == "daftar_tugas":
        rows = records.tasks(uid, limit=100, offset=_skip(a, 100))
        for r in rows:
            r["deadline"] = timeutil.format_waktu(r.pop("deadline_at"), tz) or r["deadline"]
        return rows
    if name == "selesaikan_tugas":
        return {"status": "berhasil" if records.set_task_done(uid, int(a["id"])) else "tidak ditemukan"}
    if name == "simpan_catatan":
        return records.add_note(uid, a["topik"], a["isi"])
    if name == "cari_catatan":
        found = records.notes(uid, a.get("query", ""))
        return {"total": len(found), "items": _when(found[_skip(a, 10):_skip(a, 10) + 10], tz, "created_at")}
    if name == "ingat_profil":
        records.add_profile(uid, a["fakta"], a.get("kategori", "Umum"), user["display_name"])
        return {"status": "berhasil"}
    if name == "cari_file":
        return _when(files.search_text(uid, a.get("query", "")), tz, "diunggah")
    if name == "kirim_file":
        row = files.owned(uid, int(a["id"]))
        if not row:
            return {"status": "gagal", "pesan": "File yang dicari tidak ada."}
        base = config.require("BACKEND_URL").rstrip("/")
        return {"nama": row["nama_file"], "tautan": f"{base}/api/download?t={security.sign_download(row['id'])}",
                "berlaku": "10 menit"}
    if name == "daftar_sheet":
        return sheets_service.listing(uid)
    if name == "tambah_sheet":
        return sheets_service.register(uid, a["url"], a.get("nama", ""))
    if name == "baca_sheet":
        return sheets_service.read(uid, a["id"], a.get("tab", ""))
    if name == "tambah_baris_sheet":
        return sheets_service.append(uid, a["id"], a.get("tab", ""), a["baris"])
    if name == "ubah_sel_sheet":
        return sheets_service.update(uid, a["id"], a.get("tab", ""), a["perubahan"], confirmed)
    if name == "hapus_baris_sheet":
        return sheets_service.delete_row(uid, a["id"], a.get("tab", ""), a["baris"], confirmed)
    if name == "simpan_memori":
        return records.add_memory(a["isi"], a.get("kategori", "Pribadi"))
    if name == "hapus_memori":
        return {"status": "berhasil" if records.delete_memory(int(a["id"])) else "tidak ditemukan"}
    return {"status": "gagal", "pesan": "Tool tidak dikenal."}
