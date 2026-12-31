"""Alur file: batas ukuran, simpan, baca isi untuk konteks AI, dan hak akses unduh."""
import io
import mimetypes
import re
import zipfile

from app import config
from app.models import files, users
from app.services import llm, storage

TEXT_EXT = (".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".css", ".php", ".sql", ".log", ".xml", ".yml")
MAX_TEXT = 40_000


def kind_of(name: str, mime: str) -> str:
    for prefix, kind in (("image/", "foto"), ("audio/", "audio"), ("video/", "video")):
        if mime.startswith(prefix):
            return kind
    return "dokumen"


def clean_name(name: str) -> str:
    name = re.sub(r"[\\/\x00-\x1f\"<>|:*?]", "_", (name or "file").strip())[-150:]
    return name or "file"


def extract_text(name: str, mime: str, data: bytes) -> str:
    low = name.lower()
    try:
        if low.endswith(".pdf"):
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages[:60])[:MAX_TEXT]
        if low.endswith(".docx"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                info = z.getinfo("word/document.xml")
                if info.file_size > 20_000_000:
                    return ""
                xml = z.read(info).decode("utf-8", "ignore")
            return re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))[:MAX_TEXT]
        if low.endswith(".xlsx"):
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            lines = []
            for ws in book.worksheets:
                lines.append(f"[Tab {ws.title}]")
                for row in ws.iter_rows(values_only=True, max_row=300):
                    lines.append(" | ".join("" if c is None else str(c) for c in row))
            return "\n".join(lines)[:MAX_TEXT]
        if mime.startswith("text/") or low.endswith(TEXT_EXT):
            return data.decode("utf-8", "replace")[:MAX_TEXT]
        if mime.startswith("image/") and len(data) <= 6 * 1024 * 1024:
            return llm.describe_image(data, mime)[:MAX_TEXT]
    except Exception as e:                      # file rusak tidak boleh menggagalkan upload
        print(f"[baca file] {e}")
    return ""


def check_size(size: int):
    if size <= 0 or size > config.MAX_FILE_BYTES:
        raise ValueError("Ukuran file maksimal 15 MB.")


def ingest(user_id: int, name: str, data: bytes, mime: str = "", source: str = "web",
           guild_id: str = "", note: str = "") -> dict:
    check_size(len(data))
    name = clean_name(name)
    mime = mime or mimetypes.guess_type(name)[0] or "application/octet-stream"
    ref = storage.put(data, name)
    row = files.create(user_id, name, kind_of(name, mime), len(data), mime, source, guild_id, "uploading", note)
    files.add_part(row["id"], 0, ref, len(data))
    files.finish(row["id"], extract_text(name, mime, data), len(data))
    return files.get(row["id"])


# ---- upload bertahap dari web ----
def begin(user_id: int, name: str, size: int, mime: str) -> int:
    check_size(int(size))
    name = clean_name(name)
    mime = mime or mimetypes.guess_type(name)[0] or "application/octet-stream"
    return files.create(user_id, name, kind_of(name, mime), int(size), mime, "web", status="uploading")["id"]


def _pending(user_id: int, file_id: int) -> dict:
    row = files.get(file_id)
    if not row or row["user_id"] != user_id or row["status"] != "uploading":
        raise LookupError
    return row


def add_chunk(user_id: int, file_id: int, seq: int, data: bytes):
    row = _pending(user_id, file_id)
    if not 0 <= seq < 8 or not data or len(data) > config.CHUNK_BYTES:
        raise ValueError("Potongan file tidak valid.")
    others = sum(p["size"] for p in files.parts(file_id) if p["seq"] != seq)
    check_size(others + len(data))
    files.add_part(file_id, seq, storage.put(data, f"{row['nama_file']}.{seq}"), len(data))


def complete(user_id: int, file_id: int) -> dict:
    row = _pending(user_id, file_id)
    data = b"".join(storage.get(p["file_ref"]) for p in files.parts(file_id))
    check_size(len(data))
    files.finish(file_id, extract_text(row["nama_file"], row["mime"], data), len(data))
    return files.get(file_id)


# ---- unduh ----
def can_download(user: dict, row: dict) -> bool:
    if not row or row["status"] != "ready":
        return False
    if user["role"] == "admin":
        return True
    if row["user_id"] == user["id"] and not row["is_deleted"]:
        return True
    owned = {g["guild_id"] for g in users.guilds(user["id"]) if g["is_owner"]}
    return row["source"] == "discord_chat" and row["guild_id"] in owned


def chunks(row: dict):
    """Generator isi file supaya respons bisa dialirkan."""
    saved = files.parts(row["id"])
    refs = [p["file_ref"] for p in saved] or [row["file_ref"]]      # data lama: satu rujukan
    for ref in refs:
        yield storage.get(ref)
