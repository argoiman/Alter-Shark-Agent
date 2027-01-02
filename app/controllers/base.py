"""Fondasi controller: baca request, cek hak akses, jalankan di thread, balas JSON."""
import json
import time

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.models import users
from app.services import ops

NOT_FOUND = "Data atau halaman yang dicari tidak ada."


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def not_found():
    raise HttpError(404, NOT_FOUND)


class Ctx:
    def __init__(self, request, raw: bytes):
        self.request, self.raw = request, raw
        self.params = request.path_params
        self.query = request.query_params
        self.headers = request.headers
        self.background = None
        self.user = None

    @property
    def data(self) -> dict:
        try:
            value = json.loads(self.raw or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise HttpError(400, "Format data tidak valid.")
        return value if isinstance(value, dict) else {}

    def text(self, key: str, limit: int = 4000) -> str:
        return str(self.data.get(key) or "").strip()[:limit]

    @property
    def token(self) -> str:
        return self.headers.get("authorization", "").removeprefix("Bearer ").strip()

    def ip(self) -> str:
        return self.headers.get("x-real-ip") or (self.request.client.host if self.request.client else "?")


def _plain(value):
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


class Json(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(content, ensure_ascii=False, default=_plain).encode()


def endpoint(handler, auth: str = ""):
    """auth: '' (publik), 'user', atau 'admin'. Non-admin melihat 404, bukan 403."""
    def work(ctx):
        if auth:
            ctx.user = users.by_session(ctx.token) if ctx.token else None
            if not ctx.user:
                raise HttpError(401, "Sesi login diperlukan.")
            if auth == "admin" and ctx.user["role"] != "admin":
                not_found()
        return handler(ctx)

    async def view(request: Request):
        start = time.monotonic()
        ctx = Ctx(request, await request.body())
        try:
            result = await run_in_threadpool(work, ctx)
            print(f"[waktu] {request.method} {request.url.path} {(time.monotonic() - start) * 1000:.0f}ms")
        except HttpError as e:
            return Json({"detail": e.message}, e.status)
        except LookupError:
            return Json({"detail": NOT_FOUND}, 404)
        except ValueError as e:
            return Json({"detail": str(e)}, 400)
        except Exception as e:
            print(f"[{request.url.path}] {type(e).__name__}: {e}")
            await run_in_threadpool(ops.report, request.url.path, e)
            return Json({"detail": "Server sedang bermasalah."}, 500)
        if isinstance(result, Response):
            return result
        return Json(result, background=ctx.background)

    view.__name__ = handler.__name__
    return view
