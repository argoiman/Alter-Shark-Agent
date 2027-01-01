"""Jembatan penyimpanan biner. Alamat, kunci, dan tujuan seluruhnya berasal dari environment."""
import httpx

from app import config


def _api(method: str) -> str:
    return f"{config.require('STORAGE_BASE_URL').rstrip('/')}{config.require('STORAGE_KEY')}/{method}"


def put(data: bytes, name: str) -> tuple[str, str]:
    """Simpan satu potongan. Kembalikan (rujukan isi, rujukan untuk menghapus)."""
    res = httpx.post(_api("sendDocument"),
                     data={"chat_id": config.require("STORAGE_TARGET"), "disable_content_type_detection": "true"},
                     files={"document": (name, data)}, timeout=60.0)
    body = res.json()
    if not body.get("ok"):
        raise RuntimeError("Penyimpanan file sedang bermasalah.")
    result = body["result"]
    for key in ("document", "video", "audio", "animation", "voice"):
        if key in result:
            return result[key]["file_id"], str(result.get("message_id") or "")
    raise RuntimeError("Penyimpanan file sedang bermasalah.")


def remove(msg_ref: str) -> bool:
    """Hapus permanen. Kalau hapus langsung ditolak, isinya ditimpa berkas kosong."""
    if not msg_ref:
        return False
    target = config.require("STORAGE_TARGET")
    try:
        res = httpx.post(_api("deleteMessage"), data={"chat_id": target, "message_id": msg_ref}, timeout=30.0)
        if res.json().get("ok"):
            return True
        res = httpx.post(_api("editMessageMedia"), data={
            "chat_id": target, "message_id": msg_ref,
            "media": '{"type":"document","media":"attach://kosong"}'},
            files={"kosong": ("dihapus.txt", b"-")}, timeout=30.0)
        return bool(res.json().get("ok"))
    except Exception as e:
        print(f"[hapus file] {type(e).__name__}")
        return False


def get(ref: str) -> bytes:
    info = httpx.post(_api("getFile"), data={"file_id": ref}, timeout=30.0).json()
    if not info.get("ok"):
        raise RuntimeError("File tidak bisa diambil.")
    url = f"{config.require('STORAGE_FILE_URL').rstrip('/')}{config.require('STORAGE_KEY')}/{info['result']['file_path']}"
    res = httpx.get(url, timeout=60.0)
    if res.status_code != 200:
        raise RuntimeError("File tidak bisa diambil.")
    return res.content
