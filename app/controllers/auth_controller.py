from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.post("/api/auth/register")
def auth_register_email(payload: RegisterEmailPayload):
    ensure_db()
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Format email tidak valid.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password minimal 6 karakter.")
    if not payload.display_name.strip():
        raise HTTPException(status_code=400, detail="Nama tampilan wajib diisi.")

    if ambil_user_by_email(email):
        raise HTTPException(status_code=409, detail="Email sudah terdaftar. Silakan login atau bind akun.")

    user = buat_user_email(email, hash_password(payload.password), payload.display_name)
    token = buat_web_session(user["id"])
    return {"status": "berhasil", "token": token, "user": user}


@router.post("/api/auth/login")
def auth_login_email(payload: LoginEmailPayload):
    ensure_db()
    email = payload.email.strip().lower()
    user_row = ambil_user_by_email(email)
    if not user_row or not user_row.get("password_hash"):
        raise HTTPException(status_code=401, detail="Email atau password salah.")
    if not verify_password(payload.password, user_row["password_hash"]):
        raise HTTPException(status_code=401, detail="Email atau password salah.")
    if not user_row.get("is_active", True):
        raise HTTPException(status_code=403, detail="Akun dinonaktifkan.")

    token = buat_web_session(user_row["id"])
    user_public = {
        "id": user_row["id"],
        "email": user_row["email"],
        "discord_user_id": user_row["discord_user_id"],
        "discord_username": user_row["discord_username"],
        "display_name": user_row["display_name"],
        "role": user_row["role"],
    }
    return {"status": "berhasil", "token": token, "user": user_public}


@router.post("/api/auth/discord-otp")
def auth_login_discord_otp(payload: DiscordOtpLoginPayload):
    ensure_db()
    ticket = verifikasi_dan_pakai_otp_discord(payload.otp_code)
    if not ticket:
        raise HTTPException(status_code=401, detail="Kode OTP Discord tidak valid atau sudah kedaluwarsa.")

    user = login_atau_daftar_via_discord_ticket(ticket, display_name_opsional=payload.display_name)
    token = buat_web_session(user["id"])
    return {"status": "berhasil", "token": token, "user": user}


@router.post("/api/auth/bind-discord")
def auth_bind_discord(payload: BindDiscordPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    ticket = verifikasi_dan_pakai_otp_discord(payload.otp_code)
    if not ticket:
        raise HTTPException(status_code=401, detail="Kode OTP Discord tidak valid atau sudah kedaluwarsa.")

    updated_user = bind_discord_ke_user(current_user["id"], ticket)
    return {"status": "berhasil", "pesan": "Akun Discord berhasil ditautkan.", "user": updated_user}


@router.post("/api/auth/bind-email")
def auth_bind_email(payload: BindEmailPayload, current_user: dict = Depends(get_current_user)):
    ensure_db()
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Format email tidak valid.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password minimal 6 karakter.")

    updated_user = bind_email_ke_user(current_user["id"], email, hash_password(payload.password))
    return {"status": "berhasil", "pesan": "Gmail & password berhasil ditautkan.", "user": updated_user}


@router.post("/api/auth/logout")
def auth_logout(request: Request):
    token = _ekstrak_bearer_token(request)
    hapus_web_session(token)
    return {"status": "berhasil"}
