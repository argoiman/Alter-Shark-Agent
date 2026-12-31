"""Jembatan penyimpanan biner. Alamat, kunci, dan tujuan seluruhnya berasal dari environment."""
import httpx

from app import config


def _api(method: str) -> str:
    return f"{config.require('STORAGE_BASE_URL').rstrip('/')}{config.require('STORAGE_KEY')}/{method}"


def put(data: bytes, name: str) -> str:
    """Simpan satu potongan, kembalikan rujukan internalnya."""
    res = httpx.post(_api("sendDocument"),
                     data={"chat_id": config.require("STORAGE_TARGET"), "disable_content_type_detection": "true"},
                     files={"document": (name, data)}, timeout=60.0)
    body = res.json()
    if not body.get("ok"):
        raise RuntimeError("Penyimpanan file sedang bermasalah.")
    result = body["result"]
    for key in ("document", "video", "audio", "animation", "voice"):
        if key in result:
            return result[key]["file_id"]
    raise RuntimeError("Penyimpanan file sedang bermasalah.")


def get(ref: str) -> bytes:
    info = httpx.post(_api("getFile"), data={"file_id": ref}, timeout=30.0).json()
    if not info.get("ok"):
        raise RuntimeError("File tidak bisa diambil.")
    url = f"{config.require('STORAGE_FILE_URL').rstrip('/')}{config.require('STORAGE_KEY')}/{info['result']['file_path']}"
    res = httpx.get(url, timeout=60.0)
    if res.status_code != 200:
        raise RuntimeError("File tidak bisa diambil.")
    return res.content
