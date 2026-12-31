"""Google Sheets milik masing-masing pengguna. Hanya link yang didaftarkan sendiri yang bisa dibuka."""
import base64
import json
import re

import httpx

from app import config
from app.models import db


def parse_id(url: str) -> str:
    match = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})", url or "")
    if not match:
        raise ValueError("Link harus berupa link Google Sheets (docs.google.com/spreadsheets/d/...).")
    return match.group(1)


def is_link_public(sheet_id: str) -> bool:
    """Mencegah orang mendaftarkan sheet privat yang hanya dibagikan ke akun layanan."""
    res = httpx.get(f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv",
                    follow_redirects=True, timeout=15.0)
    return res.status_code == 200 and "text/html" not in res.headers.get("content-type", "")


def open_book(sheet_id: str):
    import gspread
    from google.oauth2.service_account import Credentials
    raw = config.require("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw.startswith("{"):
        raw = base64.b64decode(raw).decode()
    creds = Credentials.from_service_account_info(json.loads(raw),
                                                  scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return gspread.authorize(creds).open_by_key(sheet_id)


def _structure(book) -> str:
    out = []
    for ws in book.worksheets()[:15]:
        header = ws.row_values(1)[:20]
        out.append(f"{ws.title} [{', '.join(header)}]")
    return "; ".join(out)[:1500]


def listing(user_id):
    return db.many("SELECT id, name, url, structure FROM user_sheets WHERE user_id=%s ORDER BY id", (user_id,))


def register(user_id, url: str, name: str = "") -> dict:
    sheet_id = parse_id(url)
    if not is_link_public(sheet_id):
        raise ValueError("Sheet belum bisa diakses. Set 'Anyone with the link' sebagai Editor.")
    book = open_book(sheet_id)
    return db.one("INSERT INTO user_sheets (user_id, sheet_id, url, name, structure) VALUES (%s,%s,%s,%s,%s) "
                  "ON CONFLICT (user_id, sheet_id) DO UPDATE SET name=EXCLUDED.name, structure=EXCLUDED.structure "
                  "RETURNING id, name, url, structure",
                  (user_id, sheet_id, url.strip(), (name or book.title)[:150], _structure(book)))


def remove(user_id, item_id) -> bool:
    return db.execute("DELETE FROM user_sheets WHERE id=%s AND user_id=%s", (item_id, user_id)) > 0


def _own(user_id, item_id) -> dict:
    row = db.one("SELECT * FROM user_sheets WHERE id=%s AND user_id=%s", (int(item_id), user_id))
    if not row:
        raise ValueError("Sheet itu tidak ada di daftar lu.")
    return row


def _tab(book, name: str):
    for ws in book.worksheets():
        if ws.title.strip().lower() == (name or "").strip().lower():
            return ws
    titles = [w.title for w in book.worksheets()]
    if not name and len(titles) == 1:
        return book.worksheets()[0]
    raise ValueError(f"Tab tidak ditemukan. Tab yang ada: {', '.join(titles)}")


def read(user_id, item_id, tab: str = "") -> dict:
    book = open_book(_own(user_id, item_id)["sheet_id"])
    sheets = [_tab(book, tab)] if tab else book.worksheets()[:8]
    data = {}
    for ws in sheets:
        rows = ws.get_all_values()[:200]
        data[ws.title] = [{"baris": i + 1, "isi": r} for i, r in enumerate(rows) if any(c.strip() for c in r)]
    db.execute("UPDATE user_sheets SET structure=%s WHERE id=%s AND user_id=%s",
               (_structure(book), int(item_id), user_id))
    return {"spreadsheet": book.title, "tab": data}


def append(user_id, item_id, tab: str, row: list) -> dict:
    book = open_book(_own(user_id, item_id)["sheet_id"])
    ws = _tab(book, tab)
    ws.append_row(row, value_input_option="USER_ENTERED")
    return {"spreadsheet": book.title, "tab": ws.title, "baris_ditambahkan": row}


def update(user_id, item_id, tab: str, changes: list, confirmed: bool = False) -> dict:
    """Ubah banyak sel. Menimpa lebih dari 5 sel berisi wajib dikonfirmasi pengguna."""
    book = open_book(_own(user_id, item_id)["sheet_id"])
    ws = _tab(book, tab)
    payload = []
    for item in changes[:200]:
        cell = str(item.get("sel", "")).strip().upper()
        if not re.match(r"^[A-Z]{1,3}[0-9]{1,6}$", cell):
            raise ValueError(f"Koordinat sel tidak valid: {cell}")
        payload.append({"range": cell, "values": [[str(item.get("nilai", ""))]]})
    if not payload:
        raise ValueError("Tidak ada perubahan.")
    if not confirmed:
        current = ws.batch_get([p["range"] for p in payload])
        filled = sum(1 for block in current if block and block[0] and str(block[0][0]).strip())
        if filled > 5:
            return {"status": "butuh_konfirmasi",
                    "pesan": f"Ini akan menimpa {filled} sel berisi di tab {ws.title}. Minta pengguna setuju dulu."}
    ws.batch_update(payload, value_input_option="USER_ENTERED")
    return {"spreadsheet": book.title, "tab": ws.title, "jumlah_sel": len(payload), "contoh": payload[:5]}


def delete_row(user_id, item_id, tab: str, row: int, confirmed: bool = False) -> dict:
    book = open_book(_own(user_id, item_id)["sheet_id"])
    ws = _tab(book, tab)
    values = ws.row_values(int(row))
    if not confirmed:
        return {"status": "butuh_konfirmasi",
                "pesan": f"Baris {row} berisi {values}. Minta pengguna setuju sebelum dihapus."}
    ws.delete_rows(int(row))
    return {"spreadsheet": book.title, "tab": ws.title, "baris_dihapus": values}
