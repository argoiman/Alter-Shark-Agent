from fastapi import APIRouter
from app.core import shared
globals().update(vars(shared))
router = APIRouter()


@router.post("/api/discord/setup-otp-channel")
def api_setup_otp_channel(payload: SetupOtpGuildPayload, owner_user: dict = Depends(require_owner)):
    ensure_db()
    return pasang_panel_otp_di_guild(payload.guild_id.strip())


@router.get("/setup-webhook")
def setup_webhook(request: Request):
    """Buka URL ini sekali di browser setelah deploy ke Vercel untuk mendaftarkan webhook Telegram."""
    init_db()
    base_url = str(request.base_url).rstrip("/").replace("http://", "https://")
    webhook_url = f"{base_url}/webhook/telegram"
    res = httpx.get(
        f"{TELEGRAM_API}/setWebhook",
        params={
            "url": webhook_url,
            **({"secret_token": os.getenv("TELEGRAM_WEBHOOK_SECRET")} if os.getenv("TELEGRAM_WEBHOOK_SECRET") else {}),
            "allowed_updates": '["message", "channel_post"]',
        },
    )
    return {
        "webhook_url": webhook_url,
        "telegram_response": res.json(),
    }


@router.post("/webhook/telegram")
def telegram_webhook(update: dict):
    """Menerima pesan, foto, dokumen, audio/video, dan channel post langsung dari Telegram saat di Vercel."""
    try:
        proses_update_telegram(update)
    except Exception as e:
        print(f"[Webhook Error] {e}")

    return {"ok": True}


@router.get("/setup-discord-commands")
def setup_discord_commands():
    """Buka URL ini sekali di browser untuk mendaftarkan Slash Commands (/tanya, /cuaca, /search, /materi, /profil, /reset_chat, /setup_otp)."""
    init_db()
    return daftarkan_slash_commands()


@router.post("/webhook/discord")
@router.post("/api/discord/interactions")
async def discord_webhook(request: Request, background_tasks: BackgroundTasks):
    """Menerima Discord HTTP Interactions (Ed25519 + Ephemeral OTP Button + Deferred Slash Commands)."""
    raw_body = await request.body()
    signature = request.headers.get("X-Signature-Ed25519", "")
    timestamp = request.headers.get("X-Signature-Timestamp", "")

    if not verifikasi_signature_discord(raw_body, signature, timestamp):
        raise HTTPException(status_code=401, detail="Invalid Discord request signature")

    payload = json.loads(raw_body.decode("utf-8"))
    interaction_type = payload.get("type")

    # Type 1: PING verifikasi URL dari Discord Developer Portal
    if interaction_type == 1:
        return JSONResponse(content={"type": 1})

    # Type 3: MESSAGE_COMPONENT (Klik tombol "Ambil Kode OTP Login" -> balasan Ephemeral instan)
    if interaction_type == 3:
        ensure_db()
        custom_id = (payload.get("data") or {}).get("custom_id", "")
        if custom_id == "ambil_otp_login":
            return JSONResponse(content=proses_tombol_otp_ephemeral(payload))
        return JSONResponse(content={"type": 4, "data": {"flags": 64, "content": "Tombol tidak dikenali."}})

    # Type 2: APPLICATION_COMMAND (/tanya, /cuaca, /search, /materi, /profil, /reset_chat, /setup_otp)
    if interaction_type == 2:
        background_tasks.add_task(proses_interaction_background, payload)
        return JSONResponse(content={"type": 5})

    return JSONResponse(content={"type": 1})
