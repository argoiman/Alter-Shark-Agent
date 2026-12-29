from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.get("/api/tugas")
def get_tugas(current_user: dict = Depends(get_current_user)):
    ensure_db()
    return {"data": ambil_semua_tugas(user_id=int(current_user["id"]))}


@router.post("/api/tugas")
def post_tugas(payload: TugasPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    return tambah_tugas(payload.judul, payload.deadline, payload.deskripsi, user_id=uid)


@router.patch("/api/tugas/{tugas_id}/selesai")
def patch_tugas_selesai(tugas_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = selesaikan_tugas(tugas_id, user_id=uid)
    if hasil.get("status") != "berhasil":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil


@router.delete("/api/tugas/{tugas_id}")
def delete_tugas(tugas_id: int, current_user: dict = Depends(get_current_user)):
    ensure_db()
    uid = int(current_user["id"])
    hasil = hapus_tugas(tugas_id, user_id=uid)
    if hasil.get("status") != "terhapus":
        raise HTTPException(status_code=404, detail="Not Found")
    return hasil
