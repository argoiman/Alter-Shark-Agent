import os
import io
import re
import json
import base64
from datetime import datetime, timezone, timedelta
import httpx
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

try:
    import openpyxl
except ImportError:
    openpyxl = None

load_dotenv()

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

def _ekstrak_sheet_id(link_atau_id: str) -> str:
    """Mengambil Spreadsheet/File ID dari URL Google Drive/Sheets lengkap maupun ID langsung."""
    teks = (link_atau_id or "").strip()
    match = re.search(r"/d/([a-zA-Z0-9-_]+)", teks)
    if match:
        return match.group(1)
    return teks

def _get_spreadsheet(spreadsheet_url: str = ""):
    """Membuka Google Spreadsheet asli dari link/ID parameter atau default GOOGLE_SHEET_ID."""
    raw_creds = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    target_id = _ekstrak_sheet_id(spreadsheet_url) or _ekstrak_sheet_id(os.getenv("GOOGLE_SHEET_ID", ""))

    if not raw_creds:
        return None, "Kredensial GOOGLE_SERVICE_ACCOUNT_JSON belum dipasang di environment variables."
    if not target_id:
        return None, "Link/ID Spreadsheet belum diberikan dan GOOGLE_SHEET_ID default masih kosong."

    try:
        if raw_creds.startswith("{"):
            info = json.loads(raw_creds)
        else:
            decoded = base64.b64decode(raw_creds).decode("utf-8")
            info = json.loads(decoded)

        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
        client = gspread.authorize(creds)
        spreadsheet = client.open_by_key(target_id)
        return spreadsheet, None
    except Exception as e:
        return None, str(e)

def _baca_xlsx_publik(target_id: str, nama_sheet: str = "Sheet1", limit: int = 25) -> dict:
    """Fallback membaca file .xlsx di Google Drive (Anyone with the link) menggunakan openpyxl."""
    if openpyxl is None:
        return {"status": "gagal", "pesan": "Library openpyxl belum terpasang di server."}

    export_url = f"https://docs.google.com/spreadsheets/d/{target_id}/export?format=xlsx"
    try:
        res = httpx.get(export_url, follow_redirects=True, timeout=15.0)
        if res.status_code != 200 or b"<!DOCTYPE html>" in res.content[:200]:
            return {
                "status": "gagal",
                "pesan": "File .xlsx tidak bisa diunduh. Pastikan akses link Drive diset 'Anyone with the link' (Siapa saja yang memiliki link).",
            }

        wb = openpyxl.load_workbook(io.BytesIO(res.content), data_only=True)
        daftar_tab = wb.sheetnames
        target_tab = nama_sheet if nama_sheet in daftar_tab else daftar_tab[0]
        ws = wb[target_tab]

        rows = []
        for row in ws.iter_rows(values_only=True):
            baris_str = ["" if cell is None else str(cell) for cell in row]
            if any(c.strip() for c in baris_str):
                rows.append(baris_str)
            if len(rows) >= limit:
                break

        return {
            "status": "berhasil",
            "format_sumber": "Excel (.xlsx) via Drive Export",
            "tab_dibaca": target_tab,
            "semua_tab_tersedia": daftar_tab,
            "total_baris_terbaca": len(rows),
            "data": rows,
            "catatan": "File ini berformat .xlsx sehingga hanya bisa dibaca. Jika ingin diedit otomatis oleh bot, buka file di Drive lalu klik File -> Save as Google Sheets dan Share Editor ke email robot.",
        }
    except Exception as e:
        return {"status": "gagal", "pesan": f"Gagal membaca file .xlsx: {e}"}

def baca_spreadsheet(nama_sheet: str = "Sheet1", limit: int = 25, spreadsheet_url: str = "") -> dict:
    """Membaca baris data dari Google Sheets asli maupun file .xlsx publik di Google Drive."""
    target_id = _ekstrak_sheet_id(spreadsheet_url) or _ekstrak_sheet_id(os.getenv("GOOGLE_SHEET_ID", ""))
    ss, err = _get_spreadsheet(spreadsheet_url)

    if err:
        if target_id and (
            "not supported for this document" in err.lower()
            or "403" in err
            or "404" in err
            or "permission" in err.lower()
        ):
            return _baca_xlsx_publik(target_id, nama_sheet=nama_sheet, limit=limit)
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    try:
        daftar_tab = [w.title for w in ss.worksheets()]
        target_tab = nama_sheet if nama_sheet in daftar_tab else daftar_tab[0]
        ws = ss.worksheet(target_tab)
        rows = ws.get_all_values()
        return {
            "status": "berhasil",
            "format_sumber": "Google Sheets Native",
            "nama_spreadsheet": ss.title,
            "tab_dibaca": target_tab,
            "semua_tab_tersedia": daftar_tab,
            "total_baris": len(rows),
            "data": rows[:limit],
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def tambah_baris_spreadsheet(data_baris: list, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Menambahkan 1 baris baru di bagian paling bawah tab worksheet (khusus Google Sheets native)."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        if "not supported for this document" in err.lower():
            return {
                "status": "gagal",
                "pesan": "File ini masih berformat Excel (.xlsx), sehingga Google API menolak pengeditan langsung. Buka file di Drive -> klik 'File' -> 'Save as Google Sheets', Share Editor ke email robot, lalu kirim link barunya.",
            }
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet (pastikan sudah di-Share Editor ke email robot): {err}"}

    try:
        ws = ss.worksheet(nama_sheet)
        ws.append_row(data_baris, value_input_option="USER_ENTERED")
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab": nama_sheet,
            "baris_ditambahkan": data_baris,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def update_sel_spreadsheet(sel: str, nilai: str, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Mengubah isi satu sel tertentu (misal 'B2') pada worksheet (khusus Google Sheets native)."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        if "not supported for this document" in err.lower():
            return {
                "status": "gagal",
                "pesan": "File ini masih berformat Excel (.xlsx), sehingga Google API menolak pengeditan sel langsung. Buka file di Drive -> klik 'File' -> 'Save as Google Sheets', Share Editor ke email robot, lalu kirim link barunya.",
            }
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet (pastikan sudah di-Share Editor ke email robot): {err}"}

    try:
        ws = ss.worksheet(nama_sheet)
        ws.update_acell(sel, nilai)
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab": nama_sheet,
            "sel": sel,
            "nilai_baru": nilai,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def auto_catat_transaksi_sheet(keterangan: str, nominal: int, kategori: str):
    """Otomatis menyalin transaksi baru ke tab 'Transaksi' di spreadsheet default jika dikonfigurasi."""
    if not os.getenv("GOOGLE_SHEET_ID", "").strip():
        return
    ss, err = _get_spreadsheet()
    if err:
        return
    try:
        try:
            ws = ss.worksheet("Transaksi")
        except gspread.WorksheetNotFound:
            ws = ss.add_worksheet(title="Transaksi", rows=1000, cols=5)
            ws.append_row(["Waktu (WIB)", "Keterangan", "Nominal", "Kategori"])

        wib = timezone(timedelta(hours=7))
        waktu_str = datetime.now(wib).strftime("%Y-%m-%d %H:%M")
        ws.append_row([waktu_str, keterangan, nominal, kategori], value_input_option="USER_ENTERED")
    except Exception as e:
        print(f"[Sheets Sync Warning] {e}")

def auto_catat_arsip_sheet(nama_file: str, tipe_file: str, ukuran_kb: int, telegram_file_id: str, keterangan: str):
    """Otomatis mencatat log upload file ke tab 'Arsip_File' di spreadsheet default jika dikonfigurasi."""
    if not os.getenv("GOOGLE_SHEET_ID", "").strip():
        return
    ss, err = _get_spreadsheet()
    if err:
        return
    try:
        try:
            ws = ss.worksheet("Arsip_File")
        except gspread.WorksheetNotFound:
            ws = ss.add_worksheet(title="Arsip_File", rows=1000, cols=6)
            ws.append_row(["Waktu (WIB)", "Nama File", "Tipe", "Ukuran (KB)", "Telegram File ID", "Keterangan"])

        wib = timezone(timedelta(hours=7))
        waktu_str = datetime.now(wib).strftime("%Y-%m-%d %H:%M")
        ws.append_row(
            [waktu_str, nama_file, tipe_file, ukuran_kb, telegram_file_id, keterangan],
            value_input_option="USER_ENTERED",
        )
    except Exception as e:
        print(f"[Sheets Arsip Sync Warning] {e}")