from urllib.parse import quote

from starlette.responses import StreamingResponse

from app import config
from app.controllers.base import not_found
from app.models import files, records, users
from app.services import files_service, security


def _public(row: dict) -> dict:
    return {k: row[k] for k in ("id", "nama_file", "tipe_file", "ukuran_kb", "source", "created_at", "is_deleted")}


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


def delete(ctx):
    if not files.soft_delete(ctx.user["id"], ctx.params["id"]):
        not_found()
    records.audit(ctx.user["id"], "hapus_file", str(ctx.params["id"]))
    return {"message": "File dihapus."}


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


def audit(ctx):
    """Admin melihat semua; owner server melihat file yang dikirim di servernya; lainnya 404."""
    if ctx.user["role"] == "admin":
        return {"items": files.audit()}
    owned = [g["guild_id"] for g in users.guilds(ctx.user["id"]) if g["is_owner"]]
    if not owned:
        not_found()
    return {"items": [{**r, "is_deleted": False} for r in files.audit(owned) if not r["is_deleted"]]}
