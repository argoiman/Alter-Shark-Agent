import re
from urllib.parse import quote

from starlette.responses import StreamingResponse

from app import config
from app.controllers.base import HttpError, not_found
from app.models import files, records, users
from app.services import files_service, security


def _public(row: dict) -> dict:
    out = {k: row[k] for k in ("id", "nama_file", "tipe_file", "ukuran_kb", "source", "created_at", "deskripsi")}
    out["is_deleted"] = bool(row["is_deleted"] or row["owner_removed"])
    out["punya_thumb"] = bool(row.get("punya_thumb"))
    out["di_server"] = row["source"] == "discord_chat" and bool(row["guild_id"])
    return out


def listing(ctx):
    return {"items": [_public(r) for r in files.mine(ctx.user["id"], ctx.query.get("q", ""))],
            "chunk_bytes": config.CHUNK_BYTES, "max_bytes": config.MAX_FILE_BYTES}


def begin(ctx):
    try:
        size = int(ctx.data.get("size") or 0)
    except (TypeError, ValueError):
        raise ValueError("Ukuran file tidak valid.")
    return {"id": files_service.begin(ctx.user["id"], ctx.text("name", 200), size, ctx.text("mime", 120))}


def chunk(ctx):
    files_service.add_chunk(ctx.user["id"], ctx.params["id"], ctx.params["seq"], ctx.raw)
    return {"ok": True}


def complete(ctx):
    row = files_service.complete(ctx.user["id"], ctx.params["id"])
    records.audit(ctx.user["id"], "upload_file", row["nama_file"])
    return {"item": _public(row)}


def _own(ctx) -> dict:
    row = files.owned(ctx.user["id"], ctx.params["id"])
    if not row:
        not_found()
    return row


def update(ctx):
    row, d = _own(ctx), ctx.data
    name = ctx.text("name", 200) or None
    description = str(d["deskripsi"]) if "deskripsi" in d else None
    files_service.rename(row, name, description)
    records.audit(ctx.user["id"], "ubah_file", str(row["id"]))
    return {"item": _public(files.get(row["id"]))}


def describe(ctx):
    row = _own(ctx)
    if not records.allow(f"desk:{ctx.user['id']}", 15, 60):
        raise HttpError(429, "Kebanyakan permintaan. Tunggu sebentar.")
    text = files_service.describe(row["nama_file"], row["extracted_text"], row["keterangan"])
    if not text:
        raise ValueError("Isi file ini tidak terbaca atau AI sedang tidak bisa. Isi deskripsi manual saja.")
    files.update(row["id"], description=text)
    return {"item": _public(files.get(row["id"]))}


def delete(ctx):
    row = _own(ctx)
    message = files_service.remove_own(row)
    records.audit(ctx.user["id"], "hapus_file", row["nama_file"])
    return {"message": message}


def thumb_list(ctx):
    ids = [int(x) for x in ctx.query.get("ids", "").split(",") if x.isdigit()][:40]
    return {"items": files.thumbs(ctx.user["id"], ids)}


def thumb_save(ctx):
    row, value = _own(ctx), str(ctx.data.get("thumb") or "")
    if len(value) > 40000 or not re.fullmatch(r"data:image/jpeg;base64,[A-Za-z0-9+/]+={0,2}", value):
        raise ValueError("Pratinjau tidak valid.")
    files.set_thumb(row["id"], value)
    return {"ok": True}


def source(ctx):
    """Tautan isi file milik sendiri, dipakai untuk membuat pratinjau (tidak dicatat sebagai 'dibuka')."""
    return {"path": f"/api/download?t={security.sign_download(_own(ctx)['id'])}"}


def link(ctx):
    row = files.get(ctx.params["id"])
    if not files_service.can_download(ctx.user, row):
        not_found()
    records.audit(ctx.user["id"], "buka_file", str(row["id"]))
    return {"path": f"/api/download?t={security.sign_download(row['id'])}"}


def download(ctx):
    file_id = security.read_download(ctx.query.get("t", ""))
    row = files.get(file_id) if file_id else None
    if not row or row["status"] != "ready":
        not_found()
    return StreamingResponse(files_service.chunks(row), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['nama_file'])}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


# Hanya jenis yang aman dirender. HTML dan SVG sengaja tidak ada: tampil sebagai teks saja.
MEDIA = {"png": ("image", "image/png"), "jpg": ("image", "image/jpeg"), "jpeg": ("image", "image/jpeg"),
         "gif": ("image", "image/gif"), "webp": ("image", "image/webp"), "mp4": ("video", "video/mp4"),
         "webm": ("video", "video/webm"), "mp3": ("audio", "audio/mpeg"), "ogg": ("audio", "audio/ogg"),
         "wav": ("audio", "audio/wav"), "m4a": ("audio", "audio/mp4"), "pdf": ("pdf", "application/pdf")}


def preview(ctx):
    row = files.get(ctx.params["id"])
    if not files_service.can_download(ctx.user, row):
        not_found()
    records.audit(ctx.user["id"], "pratinjau_file", str(row["id"]))
    ext = row["nama_file"].rsplit(".", 1)[-1].lower() if "." in row["nama_file"] else ""
    kind, mime = MEDIA.get(ext, ("", ""))
    text = (row["extracted_text"] or "")[:30000]
    if not kind:
        kind = "text" if text else "none"
    out = {"nama": row["nama_file"], "kind": kind, "mime": mime, "text": text,
           "path": f"/api/download?t={security.sign_download(row['id'])}"}
    return out


def audit(ctx):
    """Admin melihat semua; owner server melihat file yang dikirim di servernya; lainnya 404."""
    if ctx.user["role"] == "admin":
        return {"items": [{**r, "is_deleted": r["is_deleted"] or r["owner_removed"]} for r in files.audit()]}
    owned = [g["guild_id"] for g in users.guilds(ctx.user["id"]) if g["is_owner"]]
    if not owned:
        not_found()
    return {"items": [{**r, "is_deleted": False} for r in files.audit(owned)]}
