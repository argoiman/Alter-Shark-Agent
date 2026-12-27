import os
import re
import json
import base64
from datetime import datetime, timezone, timedelta
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

def _ekstrak_sheet_id(link_atau_id: str) -> str:
    """Mengambil Spreadsheet ID dari URL Google Sheets lengkap maupun ID langsung."""
    teks = (link_atau_id or "").strip()
    match = re.search(r"/d/([a-zA-Z0-9-_]+)", teks)
    if match:
        return match.group(1)
    return teks

def _get_spreadsheet(spreadsheet_url: str = ""):
    """Membuka Google Spreadsheet dari link/ID parameter atau default GOOGLE_SHEET_ID."""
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
        return None, f"Gagal membuka spreadsheet (pastikan sudah di-Share Editor ke email robot): {e}"

def baca_spreadsheet(nama_sheet: str = "Sheet1", limit: int = 20, spreadsheet_url: str = "") -> dict:
    """Membaca baris data dari tab worksheet tertentu di Google Sheets."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": err}

    try:
        ws = ss.worksheet(nama_sheet)
        rows = ws.get_all_values()
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab": nama_sheet,
            "total_baris": len(rows),
            "data": rows[:limit],
        }
    except Exception as e:
        daftar_tab = [w.title for w in ss.worksheets()]
        return {"status": "gagal", "pesan": str(e), "tab_tersedia": daftar_tab}

def tambah_baris_spreadsheet(data_baris: list, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Menambahkan 1 baris baru di bagian paling bawah tab worksheet."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": err}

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
    """Mengubah isi satu sel tertentu (misal 'B2') pada worksheet."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": err}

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