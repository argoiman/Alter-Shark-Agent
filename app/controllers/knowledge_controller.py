from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.get("/api/pengetahuan")
def get_pengetahuan(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_pengetahuan()}


@router.get("/api/pengetahuan/{pengetahuan_id}")
def get_detail_pengetahuan(pengetahuan_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    item = ambil_detail_pengetahuan(pengetahuan_id)
    if not item:
        raise HTTPException(status_code=404, detail="Not Found")
    return {"data": item}


@router.post("/api/pengetahuan")
def post_pengetahuan(payload: PengetahuanPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return simpan_pengetahuan(payload.topik, payload.isi, payload.sumber)


@router.delete("/api/pengetahuan/{pengetahuan_id}")
def delete_pengetahuan(pengetahuan_id: int, owner_user: dict = Depends(require_owner)):
    ensure_db()
    hasil = hapus_pengetahuan(pengetahuan_id)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil
