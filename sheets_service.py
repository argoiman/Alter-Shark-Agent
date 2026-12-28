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

def _cari_worksheet_fleksibel(ss, nama_sheet: str):
    """Mencari tab worksheet secara case-insensitive agar tidak gagal karena beda huruf besar/kecil."""
    daftar_ws = ss.worksheets()
    if not daftar_ws:
        raise gspread.WorksheetNotFound("Spreadsheet tidak memiliki tab.")
    target_lower = (nama_sheet or "").strip().lower()
    for w in daftar_ws:
        if w.title.strip().lower() == target_lower:
            return w
    return daftar_ws[0]

def _baca_xlsx_publik(target_id: str, nama_sheet: str = "", limit: int = 150, semua_tab: bool = False) -> dict:
    """Fallback membaca file .xlsx di Google Drive (Anyone with the link) menggunakan openpyxl."""
    if openpyxl is None:
        return {"status": "gagal", "pesan": "Library openpyxl belum terpasang di server."}

    export_url = f"https://docs.google.com/spreadsheets/d/{target_id}/export?format=xlsx"
    try:
        res = httpx.get(export_url, follow_redirects=True, timeout=15.0)
        if res.status_code != 200 or b"<!DOCTYPE html>" in res.content[:200]:
            return {
                "status": "gagal",
                "pesan": "File .xlsx tidak bisa diunduh. Pastikan akses link Drive diset 'Anyone with the link'.",
            }

        wb = openpyxl.load_workbook(io.BytesIO(res.content), data_only=True)
        daftar_tab = wb.sheetnames

        if semua_tab:
            hasil_semua = {}
            for tab in daftar_tab:
                ws = wb[tab]
                rows = []
                for row in ws.iter_rows(values_only=True):
                    baris_str = ["" if cell is None else str(cell) for cell in row]
                    if any(c.strip() for c in baris_str):
                        rows.append(baris_str)
                    if len(rows) >= limit:
                        break
                hasil_semua[tab] = rows
            return {
                "status": "berhasil",
                "format_sumber": "Excel (.xlsx) via Drive Export",
                "semua_tab_tersedia": daftar_tab,
                "data_per_tab": hasil_semua,
                "catatan": "File masih berformat .xlsx sehingga tidak bisa diedit langsung lewat API. Simpan sebagai Google Sheets jika ingin diedit otomatis.",
            }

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
        }
    except Exception as e:
        return {"status": "gagal", "pesan": f"Gagal membaca file .xlsx: {e}"}

def baca_spreadsheet(nama_sheet: str = "Sheet1", limit: int = 150, spreadsheet_url: str = "") -> dict:
    """Membaca isi baris data dari satu tab Google Sheets maupun file .xlsx publik di Drive."""
    target_id = _ekstrak_sheet_id(spreadsheet_url) or _ekstrak_sheet_id(os.getenv("GOOGLE_SHEET_ID", ""))
    ss, err = _get_spreadsheet(spreadsheet_url)

    if err:
        if target_id and (
            "not supported for this document" in err.lower()
            or "403" in err
            or "404" in err
            or "permission" in err.lower()
        ):
            return _baca_xlsx_publik(target_id, nama_sheet=nama_sheet, limit=limit, semua_tab=False)
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    try:
        daftar_tab = [w.title for w in ss.worksheets()]
        ws = _cari_worksheet_fleksibel(ss, nama_sheet)
        rows = ws.get_all_values()
        return {
            "status": "berhasil",
            "format_sumber": "Google Sheets Native",
            "nama_spreadsheet": ss.title,
            "tab_dibaca": ws.title,
            "semua_tab_tersedia": daftar_tab,
            "total_baris": len(rows),
            "data": rows[:limit],
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def baca_semua_tab_spreadsheet(spreadsheet_url: str = "", limit_per_tab: int = 150) -> dict:
    """Membaca seluruh tab worksheet sekaligus dalam satu kali panggil (termasuk nomor baris agar akurat saat edit)."""
    target_id = _ekstrak_sheet_id(spreadsheet_url) or _ekstrak_sheet_id(os.getenv("GOOGLE_SHEET_ID", ""))
    ss, err = _get_spreadsheet(spreadsheet_url)

    if err:
        if target_id and (
            "not supported for this document" in err.lower()
            or "403" in err
            or "404" in err
            or "permission" in err.lower()
        ):
            return _baca_xlsx_publik(target_id, limit=limit_per_tab, semua_tab=True)
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    try:
        hasil_per_tab = {}
        daftar_tab = []
        for ws in ss.worksheets():
            daftar_tab.append(ws.title)
            rows = ws.get_all_values()[:limit_per_tab]
            # Sertakan nomor baris asli (1-based) agar AI tidak salah koordinat sel saat batch_update
            baris_bernomor = [
                {"baris_ke": idx + 1, "isi": row}
                for idx, row in enumerate(rows)
                if any(cell.strip() for cell in row)
            ]
            hasil_per_tab[ws.title] = {
                "total_baris": len(rows),
                "data": baris_bernomor,
            }

        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "semua_tab_tersedia": daftar_tab,
            "isi_semua_tab": hasil_per_tab,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def tambah_baris_spreadsheet(data_baris: list, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Menambahkan 1 baris baru di bagian paling bawah tab worksheet."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    try:
        ws = _cari_worksheet_fleksibel(ss, nama_sheet)
        ws.append_row(data_baris, value_input_option="USER_ENTERED")
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab": ws.title,
            "baris_ditambahkan": data_baris,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def update_sel_spreadsheet(sel: str, nilai: str, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Mengubah isi satu sel tertentu (misal 'B2') pada worksheet."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    try:
        ws = _cari_worksheet_fleksibel(ss, nama_sheet)
        ws.update_acell(sel, nilai)
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab": ws.title,
            "sel": sel,
            "nilai_baru": nilai,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": str(e)}

def batch_update_spreadsheet(updates: list, nama_sheet: str = "Sheet1", spreadsheet_url: str = "") -> dict:
    """Mengubah banyak sel sekaligus dalam satu kali panggil API Google Sheets."""
    ss, err = _get_spreadsheet(spreadsheet_url)
    if err:
        return {"status": "gagal", "pesan": f"Gagal membuka spreadsheet: {err}"}

    if not updates:
        return {"status": "gagal", "pesan": "Daftar sel yang akan di-update kosong."}

    try:
        ws = _cari_worksheet_fleksibel(ss, nama_sheet)
        payload = []
        for item in updates:
            sel = str(item.get("sel", "")).strip()
            nilai = str(item.get("nilai", ""))
            if sel:
                payload.append({"range": sel, "values": [[nilai]]})

        if not payload:
            return {"status": "gagal", "pesan": "Tidak ada koordinat sel yang valid dalam daftar updates."}

        ws.batch_update(payload, value_input_option="USER_ENTERED")
        return {
            "status": "berhasil",
            "nama_spreadsheet": ss.title,
            "tab_diupdate": ws.title,
            "jumlah_sel_diubah": len(payload),
            "contoh_perubahan": payload[:5],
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