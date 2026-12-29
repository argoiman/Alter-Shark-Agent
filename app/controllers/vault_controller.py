import os, io, base64, httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from app.core.auth import get_current_user
from app.models.extra import q, siapkan, log

router = APIRouter()
MAKS = 15 * 1024 * 1024
TIDAK_ADA = HTTPException(404, "Data atau halaman yang dicari tidak ada")

def tg(metode):
    return f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/{metode}"

def teks(nama, data):
    try:
        ext = nama.lower().rsplit(".", 1)[-1]
        if ext in ("jpg", "jpeg", "png", "webp"):
            from google import genai
            from google.genai import types
            gambar = types.Part.from_bytes(data=data, mime_type="image/" + ext.replace("jpg", "jpeg"))
            return genai.Client(api_key=os.getenv("GEMINI_API_KEY")).models.generate_content(model=os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite", contents=[gambar, "Deskripsikan dan salin semua teks di gambar ini."]).text[:8000]
        if nama.lower().endswith(".pdf"):
            from pypdf import PdfReader
            return "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages[:15])[:8000]
        if nama.lower().endswith((".txt", ".md", ".csv", ".json", ".py", ".js", ".php", ".html")):
            return data.decode("utf-8", "ignore")[:8000]
    except Exception:
        pass
    return ""

@router.post("/api/arsip/chunk")
def chunk(p: dict, u: dict = Depends(get_current_user)):
    siapkan()
    uid, up, i, n = u["id"], str(p["id"])[:40], int(p["idx"]), int(p["total"])
    data = base64.b64decode(p["data"])
    if not (0 <= i < n <= 5) or len(data) > 3 * 1024 * 1024:
        raise HTTPException(413, "Maksimal 15 MB")
    q("DELETE FROM upload_chunks WHERE at<NOW()-INTERVAL '1 hour'")
    q("INSERT INTO upload_chunks(uid,upload_id,idx,data) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING", (uid, up, i, data))
    rows = q("SELECT data FROM upload_chunks WHERE uid=%s AND upload_id=%s ORDER BY idx", (uid, up))
    if len(rows) < n:
        return {"selesai": False}
    isi = b"".join(bytes(r["data"]) for r in rows)
    q("DELETE FROM upload_chunks WHERE uid=%s AND upload_id=%s", (uid, up))
    if len(isi) > MAKS:
        raise HTTPException(413, "Maksimal 15 MB")
    nama = os.path.basename(str(p["nama"]))[:150]
    res = httpx.post(tg("sendDocument"), data={"chat_id": os.getenv("TELEGRAM_VAULT_CHANNEL_ID"), "disable_content_type_detection": "true"}, files={"document": (nama, isi)}, timeout=60).json()
    if not res.get("ok"):
        raise HTTPException(502, "Penyimpanan gagal")
    m = res["result"]
    d = m.get("document") or m.get("audio") or m.get("video") or m.get("animation")
    fid = q("INSERT INTO arsip_file(nama_file,tipe_file,ukuran_kb,telegram_file_id,vault_message_id,uploader_id,isi) VALUES(%s,'dokumen',%s,%s,%s,%s,%s) RETURNING id",
      (nama, len(isi) // 1024, d["file_id"], m["message_id"], uid, teks(nama, isi).replace("\x00", "")))
    log("upload " + nama, uid)
    return {"selesai": True, "id": fid[0]["id"]}

@router.get("/api/arsip")
def daftar(u: dict = Depends(get_current_user)):
    siapkan()
    kolom = "SELECT a.id,a.nama_file,a.tipe_file,a.ukuran_kb,a.keterangan,a.created_at"
    if u["role"] == "owner":
        return q(kolom + ",a.hidden,COALESCE(x.display_name,'Owner') AS pengunggah FROM arsip_file a LEFT JOIN users x ON x.id=a.uploader_id ORDER BY a.id DESC")
    return q(kolom + " FROM arsip_file a WHERE a.uploader_id=%s AND NOT a.hidden ORDER BY a.id DESC", (u["id"],))

def milik(fid, u):
    siapkan()
    r = q("SELECT * FROM arsip_file WHERE id=%s", (fid,))
    if not r or (u["role"] != "owner" and (r[0]["uploader_id"] != u["id"] or r[0]["hidden"])):
        raise TIDAK_ADA
    return r[0]

@router.delete("/api/arsip/{fid}")
def hapus(fid: int, u: dict = Depends(get_current_user)):
    milik(fid, u)
    q("UPDATE arsip_file SET hidden=TRUE WHERE id=%s", (fid,))
    log(f"hapus file {fid}", u["id"])
    return {"status": "terhapus", "pesan": "File dihapus."}

@router.get("/api/file/{fid}")
def unduh(fid: int, u: dict = Depends(get_current_user)):
    f = milik(fid, u)
    info = httpx.get(tg("getFile"), params={"file_id": f["telegram_file_id"]}, timeout=30).json()
    if not info.get("ok"):
        raise TIDAK_ADA
    url = f"https://api.telegram.org/file/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/{info['result']['file_path']}"
    def alir():
        with httpx.stream("GET", url, timeout=60) as r:
            yield from r.iter_bytes()
    log(f"buka file {fid}", u["id"])
    return StreamingResponse(alir(), media_type="application/octet-stream", headers={"Content-Disposition": "attachment"})
