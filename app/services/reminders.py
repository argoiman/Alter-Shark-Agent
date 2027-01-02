"""Logika pengingat, jadwal, anggaran, utang, dan ringkasan pagi."""
import calendar
from datetime import date, datetime, timedelta

import httpx

from app import config
from app.models import planner, records, users
from app.services import discord_api, security, timeutil

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
ULANG = ("sekali", "harian", "mingguan", "bulanan")
OFFSETS = {"h1": (timedelta(days=1), "besok"), "j1": (timedelta(hours=1), "1 jam lagi"),
           "tepat": (timedelta(), "sekarang")}


def _tz(user):
    return user.get("timezone") or "Asia/Jakarta"


def rupiah(value) -> str:
    return f"Rp{int(value):,}".replace(",", ".")


# ---- pengiriman ----
def deliver(user: dict, text: str):
    """Selalu masuk kotak pemberitahuan web; ke DM Discord dan Telegram admin kalau bisa."""
    planner.notify(user["id"], text)
    if user.get("discord_user_id"):
        try:
            channel = discord_api.call("POST", "/users/@me/channels", json={"recipient_id": user["discord_user_id"]})
            discord_api.send(channel["id"], text)
        except Exception as e:               # DM ditutup atau tidak satu server: cukup di web
            print(f"[dm] {type(e).__name__}")
    if user.get("role") == "admin":
        try:
            from app.services import telegram_bot
            chat_id = config.env("TELEGRAM_ADMIN_ID") or records.setting("telegram_admin_id")
            if chat_id:
                telegram_bot.send(chat_id, text)
        except Exception as e:
            print(f"[telegram] {type(e).__name__}")


# ---- penjadwalan (Upstash QStash) ----
def hook_key() -> str:
    return security.token_hash("qstash:" + config.env("APP_SECRET"))


def schedule(row: dict) -> bool:
    """Minta QStash memanggil kita pada waktunya. Paket gratis: paling jauh 7 hari."""
    token, backend = config.env("QSTASH_TOKEN"), config.env("BACKEND_URL").rstrip("/")
    if not token or not backend or row["waktu"] > timeutil.sekarang("Asia/Jakarta") + timedelta(days=7):
        return False
    base = config.env("QSTASH_URL", "https://qstash.upstash.io").rstrip("/")
    try:
        res = httpx.post(f"{base}/v2/publish/{backend}/api/hooks/reminders", content=b"{}", timeout=10.0, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "Upstash-Not-Before": str(int(row["waktu"].timestamp())), "Upstash-Retries": "2",
            "Upstash-Forward-X-Hook-Key": hook_key()})
    except Exception as e:
        print(f"[qstash] {type(e).__name__}")
        return False
    if res.status_code >= 300:
        print(f"[qstash] {res.status_code} {res.text[:150]}")
        return False
    planner.mark_scheduled(row["id"])
    return True


def _next(when: datetime, repeat: str, tz: str, anchor: int = None):
    """anchor = tanggal asli pengingat bulanan, supaya tanggal 31 tidak bergeser jadi 28 selamanya."""
    if repeat == "sekali":
        return None
    local = when.astimezone(timeutil.zona(tz))
    anchor = anchor or local.day
    now = timeutil.sekarang(tz) + timedelta(seconds=60)
    while local <= now:
        if repeat == "harian":
            local += timedelta(days=1)
        elif repeat == "mingguan":
            local += timedelta(weeks=1)
        else:
            year, month = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
            local = local.replace(year=year, month=month,
                                  day=min(anchor, calendar.monthrange(year, month)[1]))
    return local


def run_due() -> int:
    sent = 0
    for row in planner.due():
        user = users.get(row["user_id"])
        if not user:
            continue
        later = _next(row["waktu"], row["ulang"], _tz(user), row["tanggal"])
        if not planner.claim(row, later):
            continue
        if user["is_active"]:
            deliver(user, f"⏰ {row['judul']}")
            sent += 1
        if later:
            schedule({**row, "waktu": later})
    return sent


def sweep() -> int:
    """Dipanggil harian: jadwalkan yang sudah masuk jangkauan 7 hari."""
    return sum(schedule(row) for row in planner.unscheduled())


def create(user: dict, title: str, when: datetime, repeat="sekali", source="manual", ref=None) -> dict:
    if not str(title or "").strip():
        raise ValueError("Isi pengingat wajib diisi.")
    if repeat not in ULANG:
        raise ValueError("Pengulangan tidak dikenal.")
    if not when:
        raise ValueError("Waktu pengingat wajib diisi.")
    anchor = when.astimezone(timeutil.zona(_tz(user))).day
    if when <= timeutil.sekarang(_tz(user)):
        if repeat == "sekali":
            raise ValueError("Waktu pengingat sudah lewat.")
        when = _next(when, repeat, _tz(user))
    row = planner.add_reminder(user["id"], title, when, repeat, source, ref, anchor)
    schedule(row)
    return row


# ---- tugas ----
def sync_task(user: dict, task: dict):
    """Buat ulang pengingat milik satu tugas sesuai tenggat dan pilihannya."""
    planner.drop_source(user["id"], "tugas", task["id"])
    if task.get("status") != "pending" or not task.get("deadline_at"):
        return
    for code in (task.get("ingatkan") or "").split(","):
        if code not in OFFSETS:
            continue
        offset, label = OFFSETS[code]
        when = task["deadline_at"] - offset
        if when > timeutil.sekarang(_tz(user)):
            create(user, f"Tugas \"{task['judul']}\" tenggat {label} "
                         f"({timeutil.format_waktu(task['deadline_at'], _tz(user))})", when, "sekali", "tugas", task["id"])


def apply_task(user: dict, row: dict, value=None) -> dict:
    """Dipanggil setelah tugas dibuat/diubah. value None = pilihan pengingat tidak berubah."""
    if value is not None:
        row["ingatkan"] = clean_offsets(value)
        records.set_task_reminder(user["id"], row["id"], row["ingatkan"])
    sync_task(user, row)
    return row


def forget_task(user: dict, task_id: int):
    planner.drop_source(user["id"], "tugas", task_id)


def clean_offsets(value) -> str:
    return ",".join(c for c in OFFSETS if c in str(value or "").split(","))


# ---- jadwal kuliah ----
def _clock(value, required=True):
    text = str(value or "").strip().replace(".", ":")
    if not text and not required:
        return None
    try:
        return datetime.strptime(text, "%H:%M").strftime("%H:%M")
    except ValueError:
        raise ValueError("Jam ditulis 24 jam, misalnya 13:30.")


def add_class(user: dict, hari, mulai, selesai, matkul, ruang="", ingatkan=30) -> dict:
    day = next((i for i, n in enumerate(HARI) if str(hari).strip().lower() in (n.lower(), str(i))), None)
    if day is None:
        raise ValueError("Hari tidak dikenal.")
    if not str(matkul or "").strip():
        raise ValueError("Nama mata kuliah wajib diisi.")
    remind = None if str(ingatkan) in ("", "None", "-1") else max(0, min(int(ingatkan), 24 * 60))
    row = planner.add_class(user["id"], day, _clock(mulai), _clock(selesai, False), str(matkul).strip(),
                            str(ruang or "").strip(), remind)
    if remind is not None:
        now = timeutil.sekarang(_tz(user))
        hour, minute = map(int, row["mulai"].split(":"))
        start = (now + timedelta(days=(day - now.weekday()) % 7)).replace(hour=hour, minute=minute, second=0,
                                                                         microsecond=0)
        when = start - timedelta(minutes=remind)
        if when <= now:
            when += timedelta(weeks=1)
        where = f" di {row['ruang']}" if row["ruang"] else ""
        create(user, f"Kuliah {row['matkul']} jam {row['mulai']}{where}", when, "mingguan", "jadwal", row["id"])
    return row


def delete_class(user: dict, item_id: int) -> bool:
    planner.drop_source(user["id"], "jadwal", item_id)
    return planner.delete_class(user["id"], item_id)


# ---- utang ----
def add_debt(user: dict, nama, nominal, arah, keterangan="", jatuh_tempo="") -> dict:
    nominal = int(nominal or 0)
    if not str(nama or "").strip() or not 0 < nominal < 10**13:
        raise ValueError("Nama dan nominal wajib diisi dengan benar.")
    if arah not in ("saya", "dia"):
        raise ValueError("Arah utang tidak dikenal.")
    due = date.fromisoformat(str(jatuh_tempo)[:10]) if jatuh_tempo else None
    row = planner.add_debt(user["id"], str(nama).strip(), nominal, arah, str(keterangan or ""), due)
    if due:
        when = datetime(due.year, due.month, due.day, 9, 0, tzinfo=timeutil.zona(_tz(user)))
        text = (f"Bayar utang ke {row['nama']} {rupiah(nominal)}" if arah == "saya"
                else f"Tagih {row['nama']} {rupiah(nominal)}")
        if when > timeutil.sekarang(_tz(user)):
            create(user, f"{text} (jatuh tempo hari ini)", when, "sekali", "utang", row["id"])
    return row


def close_debt(user: dict, item_id: int, delete=False) -> bool:
    planner.drop_source(user["id"], "utang", item_id)
    return (planner.delete_debt if delete else planner.pay_debt)(user["id"], item_id)


# ---- anggaran ----
def budget_status(user: dict) -> list:
    now = timeutil.sekarang(_tz(user))
    spent = {r["kategori"]: r["total"] for r in
             planner.spent_by_category(user["id"], now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))}
    return [{"kategori": b["kategori"], "batas": b["batas"], "peringatan": b["peringatan"],
             "terpakai": spent.get(b["kategori"].lower(), 0) if b["kategori"] else sum(spent.values())}
            for b in planner.budgets(user["id"])]


def check_budgets(user: dict) -> list:
    """Kirim peringatan saat 80% dan 100%, sekali per bulan per tingkat."""
    month = f"{timeutil.sekarang(_tz(user)):%Y-%m}"
    warnings = []
    for b in budget_status(user):
        level = 100 if b["terpakai"] >= b["batas"] else 80 if b["terpakai"] * 5 >= b["batas"] * 4 else 0
        sent_month, _, sent_level = (b["peringatan"] or "").partition(":")
        if not level or (sent_month == month and int(sent_level or 0) >= level):
            continue
        name = b["kategori"] or "total"
        text = (f"⚠️ Anggaran {name} bulan ini {'sudah habis' if level == 100 else 'hampir habis'}: "
                f"{rupiah(b['terpakai'])} dari {rupiah(b['batas'])}")
        planner.mark_warned(user["id"], b["kategori"], f"{month}:{level}")
        deliver(user, text)
        warnings.append(text)
    return warnings


# ---- ringkasan pagi ----
def briefing_text(user: dict) -> str:
    from app.services import web_search
    tz = _tz(user)
    now = timeutil.sekarang(tz)
    lines = [f"☀️ Pagi, {user['display_name']}. {timeutil.format_waktu(now, tz)}"]
    classes = planner.classes(user["id"], now.weekday())
    if classes:
        lines += ["", "Kuliah hari ini:"] + [f"- {c['mulai']} {c['matkul']} {c['ruang']}".rstrip() for c in classes]
    tasks = records.tasks(user["id"], "pending")
    lines += ["", f"Tugas belum selesai: {len(tasks)}"]
    for t in tasks[:6]:
        late = " (LEWAT)" if t["deadline_at"] and t["deadline_at"] < now else ""
        lines.append(f"- {t['judul']}: {timeutil.format_waktu(t['deadline_at'], tz) or t['deadline']}{late}")
    today = [r for r in planner.reminders(user["id"]) if r["waktu"].astimezone(timeutil.zona(tz)).date() == now.date()]
    if today:
        lines += ["", "Pengingat hari ini:"] + [
            f"- {r['waktu'].astimezone(timeutil.zona(tz)):%H.%M} {r['judul']}" for r in today[:8]]
    money = records.finance_summary(user["id"], tz)
    lines += ["", f"Pengeluaran bulan ini {rupiah(money['bulan_ini'])}, saldo {rupiah(money['saldo'])}"]
    for b in budget_status(user):
        lines.append(f"- Anggaran {b['kategori'] or 'total'}: {rupiah(b['terpakai'])} / {rupiah(b['batas'])}")
    debts = planner.debts(user["id"])
    if debts:
        lines.append(f"Utang/piutang belum lunas: {len(debts)}")
    city = user.get("kota") or config.env("DEFAULT_CITY")
    if city:
        try:
            weather = web_search.cek_cuaca(city)
            if weather.get("status") == "berhasil" and weather.get("prakiraan_harian"):
                day = weather["prakiraan_harian"][0]
                lines.append(f"Cuaca {city}: {day['kondisi']}, peluang hujan {day['peluang_hujan_persen']}%")
        except Exception as e:
            print(f"[cuaca] {type(e).__name__}")
    return "\n".join(lines)
