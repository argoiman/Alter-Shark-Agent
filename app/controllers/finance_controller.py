from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.get("/api/transaksi")
def get_transaksi(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_transaksi(user_id=int(current_user["id"]))}


@router.post("/api/transaksi")
def post_transaksi(payload: TransaksiPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = tambah_transaksi(payload.keterangan, payload.nominal, payload.kategori, user_id=uid)
    if current_user.get("role") == "owner":
        pass  # Spreadsheet bukan database: tidak disalin otomatis
    return hasil


@router.delete("/api/transaksi/{transaksi_id}")
def delete_transaksi(transaksi_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = hapus_transaksi(transaksi_id, user_id=uid)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil
