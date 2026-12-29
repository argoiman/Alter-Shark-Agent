from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.get("/api/memori")
def get_memori(owner_user: dict = Depends(require_owner)):
    ensure_db()
    return {"data": ambil_semua_memori()}


@router.post("/api/memori")
def post_memori(payload: MemoriPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return simpan_memori(payload.kategori, payload.isi)


@router.delete("/api/memori/{memori_id}")
def delete_memori(memori_id: int, owner_user: dict = Depends(require_owner)):
    ensure_db()
    hasil = hapus_memori(memori_id)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil
