"""Ringkasan, chat, keuangan, tugas, catatan, konteks server, memori, spreadsheet."""
from app.controllers.base import HttpError, not_found
from app.models import records, users
from app.services import agent, sheets_service, timeutil


def _tz(ctx):
    return ctx.user["timezone"] or "Asia/Jakarta"


def _tx(row, tz):
    return {**row, "waktu_label": timeutil.format_waktu(row["waktu"], tz)}


def _task(row, tz):
    return {**row, "deadline_label": timeutil.format_waktu(row["deadline_at"], tz) or row["deadline"]}


def overview(ctx):
    uid, tz = ctx.user["id"], _tz(ctx)
    pending = records.tasks(uid, "pending")
    total = records.counts(uid)
    return {"keuangan": records.finance_summary(uid, tz), "tugas_pending": len(pending),
            "tugas_terdekat": [_task(t, tz) for t in pending[:5]],
            "jumlah_file": total["file"], "jumlah_catatan": total["catatan"]}


# ---- chat ----
def chat_history(ctx):
    return {"items": records.history(f"user:{ctx.user['id']}", 80)}


def chat_send(ctx):
    message = ctx.text("pesan")
    if not message:
        raise ValueError("Pesan kosong.")
    if not records.allow(f"web:{ctx.user['id']}", 20, 60):
        raise HttpError(429, "Kebanyakan permintaan. Tunggu sebentar.")
    return {"jawaban": agent.ask({"user": ctx.user, "public": False, "guild_id": ""}, message,
                                 f"user:{ctx.user['id']}")}


def chat_reset(ctx):
    records.clear_history(f"user:{ctx.user['id']}")
    return {"ok": True}


# ---- keuangan ----
def finance_list(ctx):
    tz = _tz(ctx)
    return {"items": [_tx(r, tz) for r in records.transactions(ctx.user["id"])],
            "ringkasan": records.finance_summary(ctx.user["id"], tz)}


def finance_add(ctx):
    d, tz = ctx.data, _tz(ctx)
    try:
        nominal = int(d.get("nominal") or 0)
    except (TypeError, ValueError):
        raise ValueError("Nominal harus angka.")
    when = timeutil.parse_lokal(d["waktu"], tz) if d.get("waktu") else None
    row = records.add_transaction(ctx.user["id"], ctx.text("keterangan", 300), nominal, ctx.text("kategori", 50), when,
                                  ctx.text("jenis", 10))
    return {"item": _tx(row, tz)}


def finance_delete(ctx):
    if not records.delete_transaction(ctx.user["id"], ctx.params["id"]):
        not_found()
    return {"ok": True}


# ---- tugas ----
def task_list(ctx):
    return {"items": [_task(r, _tz(ctx)) for r in records.tasks(ctx.user["id"])]}


def task_add(ctx):
    tz = _tz(ctx)
    when = timeutil.parse_lokal(ctx.data["deadline"], tz) if ctx.data.get("deadline") else None
    row = records.add_task(ctx.user["id"], ctx.text("judul", 300), when, ctx.text("deskripsi", 2000))
    return {"item": _task(row, tz)}


def task_done(ctx):
    if not records.set_task_done(ctx.user["id"], ctx.params["id"]):
        not_found()
    return {"ok": True}


def task_delete(ctx):
    if not records.delete_task(ctx.user["id"], ctx.params["id"]):
        not_found()
    return {"ok": True}


# ---- catatan & konteks server ----
def note_list(ctx):
    return {"items": records.notes(ctx.user["id"], ctx.query.get("q", ""))}


def note_add(ctx):
    return {"item": records.add_note(ctx.user["id"], ctx.text("topik", 150), ctx.text("isi", 20000))}


def note_delete(ctx):
    if not records.delete_note(ctx.user["id"], ctx.params["id"]):
        not_found()
    return {"ok": True}


def _server_scope(user, manage=False) -> list:
    if user["role"] == "admin":
        return records.all_guild_ids()
    return [g["guild_id"] for g in users.guilds(user["id"]) if g["is_owner"] or not manage]


def server_list(ctx):
    manage = set(_server_scope(ctx.user, manage=True))
    names = {g["guild_id"]: g["guild_name"] for g in users.guilds(ctx.user["id"])}
    rows = records.server_context(_server_scope(ctx.user), ctx.query.get("q", ""), 100)
    return {"items": [{**r, "server": names.get(r["guild_id"]) or r["guild_id"],
                       "bisa_hapus": r["guild_id"] in manage} for r in rows]}


def server_delete(ctx):
    if not records.delete_server_item(_server_scope(ctx.user, manage=True), ctx.params["ref"]):
        not_found()
    return {"ok": True}


# ---- memori (admin) ----
def memory_list(ctx):
    return {"items": records.memories()}


def memory_add(ctx):
    return {"item": records.add_memory(ctx.text("isi", 2000), ctx.text("kategori", 50) or "Pribadi")}


def memory_delete(ctx):
    if not records.delete_memory(ctx.params["id"]):
        not_found()
    return {"ok": True}


# ---- spreadsheet ----
def sheet_list(ctx):
    return {"items": sheets_service.listing(ctx.user["id"])}


def sheet_add(ctx):
    return {"item": sheets_service.register(ctx.user["id"], ctx.text("url", 500), ctx.text("nama", 150))}


def sheet_delete(ctx):
    if not sheets_service.remove(ctx.user["id"], ctx.params["id"]):
        not_found()
    return {"ok": True}


# ---- admin ----
def admin_users(ctx):
    return {"items": users.listing()}


def admin_toggle(ctx):
    users.toggle_active(ctx.params["id"])
    records.audit(ctx.user["id"], "ubah_status_akun", str(ctx.params["id"]))
    return {"ok": True}


def admin_logs(ctx):
    return {"items": records.audit_list()}
