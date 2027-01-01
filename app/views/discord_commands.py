"""Tampilan bot: daftar slash command (lengkap dengan deskripsi) dan teks balasan."""
PRIVATE_COMMANDS = {"tanya", "upload", "file", "sheet", "profil", "reset_chat", "materi", "bantuan"}

NOTICE_ON = "Bot sekarang bisa baca dan menyimpan obrolan di channel ini. Tutup dengan /stopchat."
NOTICE_OFF = "Bot sudah tidak membaca obrolan di channel ini."


def _str(name, desc, required=True):
    return {"type": 3, "name": name, "description": desc, "required": required}


def _sub(name, desc, options=None):
    return {"type": 1, "name": name, "description": desc, "options": options or []}


COMMANDS = [
    {"name": "chat", "description": "Bot mulai baca dan ikut ngobrol di channel ini"},
    {"name": "stopchat", "description": "Bot berhenti baca channel ini"},
    {"name": "tanya", "description": "Tanya pribadi, jawabannya cuma lu yang lihat",
     "options": [_str("pesan", "Pertanyaan atau perintah")]},
    {"name": "upload", "description": "Simpan file ke vault pribadi",
     "options": [{"type": 11, "name": "file", "description": "File maksimal 15 MB", "required": True}]},
    {"name": "file", "description": "Cari dan ambil file milik lu",
     "options": [_str("kata", "Nama atau isi file", False)]},
    {"name": "sheet", "description": "Kelola link spreadsheet lu", "options": [
        _sub("tambah", "Daftarkan link Google Sheets", [_str("link", "Link sheet"), _str("nama", "Nama", False)]),
        _sub("daftar", "Lihat sheet yang terdaftar"),
        _sub("hapus", "Hapus dari daftar", [{"type": 4, "name": "id", "description": "Nomor sheet", "required": True}]),
    ]},
    {"name": "catat_server", "description": "Simpan catatan ke konteks server",
     "options": [_str("judul", "Judul catatan"), _str("isi", "Isi catatan")]},
    {"name": "materi", "description": "Cari di konteks server", "options": [_str("kata", "Kata kunci", False)]},
    {"name": "profil", "description": "Lihat yang bot ingat soal lu"},
    {"name": "reset_chat", "description": "Hapus riwayat obrolan pribadi lu"},
    {"name": "setup_otp", "description": "Pasang channel OTP (owner server atau admin)"},
    {"name": "bantuan", "description": "Lihat semua command"},
]


def help_text() -> str:
    return "\n".join(f"/{c['name']} - {c['description']}" for c in COMMANDS)


OTP_PANEL = {
    "content": "Verifikasi akun Alter Shark\nTekan tombol di bawah untuk mengambil kode verifikasi (daftar, hubungkan akun, atau lupa password). "
               "Kodenya cuma terlihat oleh lu dan berlaku 5 menit.",
    "components": [{"type": 1, "components": [
        {"type": 2, "style": 1, "label": "Ambil Kode OTP Saya", "custom_id": "ambil_otp_login"}]}],
}
