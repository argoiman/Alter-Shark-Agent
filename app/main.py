"""Router utama: hanya memetakan URL ke controller."""
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request

from app import config
from app.controllers import admin, auth, bots, planner as pl, vault, workspace as w
from app.controllers.base import Json, endpoint

app = FastAPI(title="Alter Shark", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip().rstrip("/") for o in config.env("WEB_ORIGIN").split(",") if o.strip()],
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
                   max_age=86400)


async def root(request: Request):
    return Json({"status": "ok", "app": "Alter Shark"})


ROUTES = [
    # (method, path, handler, auth)
    ("POST", "/api/auth/register", auth.register, ""),
    ("POST", "/api/auth/login", auth.login, ""),
    ("POST", "/api/auth/register-discord", auth.register_discord, ""),
    ("POST", "/api/auth/reset-password", auth.reset_password, ""),
    ("POST", "/api/auth/delete-account", auth.delete_account, "user"),
    ("POST", "/api/auth/sync-servers", auth.sync_servers, "user"),
    ("POST", "/api/auth/bind-discord", auth.bind_discord, "user"),
    ("POST", "/api/auth/credentials", auth.set_credentials, "user"),
    ("POST", "/api/auth/timezone", auth.set_timezone, "user"),
    ("POST", "/api/auth/logout", auth.logout, "user"),
    ("GET", "/api/me", auth.me, "user"),
    ("GET", "/api/overview", w.overview, "user"),
    ("GET", "/api/rooms", w.room_list, "user"),
    ("POST", "/api/rooms", w.room_add, "user"),
    ("POST", "/api/rooms/{id:int}", w.room_update, "user"),
    ("DELETE", "/api/rooms/{id:int}", w.room_delete, "user"),
    ("GET", "/api/chat", w.chat_history, "user"),
    ("POST", "/api/chat", w.chat_send, "user"),
    ("POST", "/api/chat/reset", w.chat_reset, "user"),
    ("GET", "/api/finance", w.finance_list, "user"),
    ("POST", "/api/finance", w.finance_add, "user"),
    ("GET", "/api/finance/export", w.finance_export, "user"),
    ("POST", "/api/finance/{id:int}", w.finance_update, "user"),
    ("DELETE", "/api/finance/{id:int}", w.finance_delete, "user"),
    ("GET", "/api/tasks", w.task_list, "user"),
    ("POST", "/api/tasks", w.task_add, "user"),
    ("POST", "/api/tasks/{id:int}/done", w.task_done, "user"),
    ("POST", "/api/tasks/{id:int}", w.task_update, "user"),
    ("DELETE", "/api/tasks/{id:int}", w.task_delete, "user"),
    ("GET", "/api/notes", w.note_list, "user"),
    ("POST", "/api/notes", w.note_add, "user"),
    ("POST", "/api/notes/{id:int}", w.note_update, "user"),
    ("DELETE", "/api/notes/{id:int}", w.note_delete, "user"),
    ("GET", "/api/server", w.server_list, "user"),
    ("DELETE", "/api/server/{ref}", w.server_delete, "user"),
    ("GET", "/api/sheets", w.sheet_list, "user"),
    ("POST", "/api/sheets", w.sheet_add, "user"),
    ("POST", "/api/sheets/{id:int}", w.sheet_rename, "user"),
    ("DELETE", "/api/sheets/{id:int}", w.sheet_delete, "user"),
    ("GET", "/api/reminders", pl.reminder_list, "user"),
    ("POST", "/api/reminders", pl.reminder_add, "user"),
    ("DELETE", "/api/reminders/{id:int}", pl.reminder_delete, "user"),
    ("POST", "/api/briefing", pl.briefing_save, "user"),
    ("GET", "/api/inbox", pl.inbox, "user"),
    ("POST", "/api/inbox/read", pl.inbox_read, "user"),
    ("GET", "/api/schedule", pl.class_list, "user"),
    ("POST", "/api/schedule", pl.class_add, "user"),
    ("DELETE", "/api/schedule/{id:int}", pl.class_delete, "user"),
    ("GET", "/api/finance/plan", pl.money_plan, "user"),
    ("POST", "/api/finance/budget", pl.budget_save, "user"),
    ("POST", "/api/finance/debts", pl.debt_add, "user"),
    ("POST", "/api/finance/debts/{id:int}/paid", pl.debt_paid, "user"),
    ("DELETE", "/api/finance/debts/{id:int}", pl.debt_delete, "user"),
    ("POST", "/api/finance/receipt", pl.receipt, "user"),
    ("GET", "/api/export", admin.export, "user"),
    ("GET", "/api/admin/status", admin.status, "admin"),
    ("GET", "/api/admin/usage", admin.usage, "admin"),
    ("POST", "/api/admin/limit/{id:int}", admin.set_limit, "admin"),
    ("POST", "/api/admin/announce", admin.announce, "admin"),
    ("GET", "/api/vault/thumbs", vault.thumb_list, "user"),
    ("POST", "/api/vault/{id:int}/thumb", vault.thumb_save, "user"),
    ("GET", "/api/vault/{id:int}/source", vault.source, "user"),
    ("GET", "/api/vault", vault.listing, "user"),
    ("POST", "/api/vault", vault.begin, "user"),
    ("POST", "/api/vault/{id:int}/part/{seq:int}", vault.chunk, "user"),
    ("POST", "/api/vault/{id:int}/complete", vault.complete, "user"),
    ("POST", "/api/vault/{id:int}", vault.update, "user"),
    ("POST", "/api/vault/{id:int}/describe", vault.describe, "user"),
    ("DELETE", "/api/vault/{id:int}", vault.delete, "user"),
    ("GET", "/api/vault/{id:int}/preview", vault.preview, "user"),
    ("GET", "/api/vault/{id:int}/link", vault.link, "user"),
    ("GET", "/api/audit/files", vault.audit, "user"),
    ("GET", "/api/download", vault.download, ""),
    ("GET", "/api/memory", w.memory_list, "admin"),
    ("POST", "/api/memory", w.memory_add, "admin"),
    ("DELETE", "/api/memory/{id:int}", w.memory_delete, "admin"),
    ("GET", "/api/admin/users", w.admin_users, "admin"),
    ("POST", "/api/admin/users/{id:int}/toggle", w.admin_toggle, "admin"),
    ("POST", "/api/admin/users/{id:int}/reset-password", auth.admin_reset, "admin"),
    ("GET", "/api/admin/logs", w.admin_logs, "admin"),
    ("POST", "/webhook/telegram", bots.telegram_webhook, ""),
    ("POST", "/webhook/discord", bots.discord_webhook, ""),
    ("POST", "/internal/daemon/ready", bots.daemon_ready, ""),
    ("POST", "/internal/daemon/channels", bots.daemon_channels, ""),
    ("POST", "/internal/daemon/tick", bots.daemon_tick, ""),
    ("POST", "/internal/discord/message", bots.daemon_message, ""),
    ("GET", "/api/setup", bots.setup, ""),
    ("GET", "/api/cron/briefing", bots.briefing, ""),
    ("POST", "/api/hooks/reminders", bots.reminder_hook, ""),
]

app.add_api_route("/", root, methods=["GET"])
for method, path, handler, level in ROUTES:
    app.add_api_route(path, endpoint(handler, level), methods=[method])
