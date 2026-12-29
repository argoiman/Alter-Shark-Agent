import os
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.models import extra
from fastapi.middleware.cors import CORSMiddleware
from app.core.shared import lifespan
from app.controllers import auth_controller, finance_controller, task_controller, knowledge_controller, memory_controller, vault_controller, system_controller, chat_controller, dashboard_controller, bot_controller

app = FastAPI(title="Alter Shark API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[os.getenv("FRONTEND_ORIGIN") or "*"], allow_methods=["*"], allow_headers=["*"])
for c in (auth_controller, finance_controller, task_controller, knowledge_controller, memory_controller, vault_controller, system_controller, chat_controller, dashboard_controller, bot_controller):
    app.include_router(c.router)

@app.middleware("http")
async def pengaman(req: Request, call_next):
    p = req.url.path
    tolak = JSONResponse({"detail": "Data atau halaman yang dicari tidak ada"}, 404)
    if p.startswith("/setup-") and (not os.getenv("CRON_SECRET") or req.query_params.get("key") != os.getenv("CRON_SECRET")):
        return tolak
    s = os.getenv("TELEGRAM_WEBHOOK_SECRET")
    if p == "/webhook/telegram" and s and req.headers.get("x-telegram-bot-api-secret-token") != s:
        return tolak
    if req.method == "POST" and p.startswith(("/api/auth/", "/api/chat", "/api/arsip")):
        ip = req.headers.get("x-forwarded-for", "?").split(",")[0]
        if extra.terlalu_sering(f"{ip}:{p[:9]}", 40):
            return JSONResponse({"detail": "Terlalu banyak permintaan, coba sebentar lagi."}, 429)
    r = await call_next(req)
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r

@app.middleware("http")
async def akun(req: Request, call_next):
    if req.method == "POST" and req.url.path in ("/api/auth/register", "/api/auth/login"):
        import json
        try:
            d = json.loads(await req.body())
        except ValueError:
            d = {}
        extra.siapkan()
        email = str(d.get("email", "")).strip()
        if req.url.path.endswith("register"):
            nama = str(d.get("display_name", "")).strip()
            if not email.lower().endswith("@gmail.com") or not nama or extra.q("SELECT 1 FROM users WHERE lower(display_name)=lower(%s)", (nama,)):
                return JSONResponse({"detail": "Wajib Gmail dan username yang belum dipakai."}, 400)
        elif email and "@" not in email:
            r = extra.q("SELECT email FROM users WHERE lower(display_name)=lower(%s)", (email,))
            if r:
                d["email"] = r[0]["email"]
                req._body = json.dumps(d).encode()
    return await call_next(req)
