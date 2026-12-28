import xml.etree.ElementTree as ET
from urllib.parse import quote_plus
import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

WMO_CODES = {
    0: "Cerah",
    1: "Cerah berawan",
    2: "Berawan sebagian",
    3: "Mendung / berawan tebal",
    45: "Berkabut",
    48: "Kabut tebal",
    51: "Gerimis ringan",
    53: "Gerimis sedang",
    55: "Gerimis lebat",
    61: "Hujan ringan",
    63: "Hujan sedang",
    65: "Hujan lebat",
    80: "Hujan lokal ringan",
    81: "Hujan lokal sedang",
    82: "Hujan lokal deras",
    95: "Hujan petir",
    96: "Hujan petir disertai angin kencang",
    99: "Badai petir lebat",
}

def cek_cuaca(lokasi: str) -> dict:
    """Mengecek cuaca real-time dan prakiraan hari ini/besok via Open-Meteo (100% gratis tanpa API key)."""
    try:
        geo_res = httpx.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": lokasi, "count": 1, "language": "id", "format": "json"},
            timeout=8.0,
        )
        geo_data = geo_res.json().get("results")
        if not geo_data:
            return {"status": "gagal", "pesan": f"Lokasi '{lokasi}' tidak ditemukan."}

        tempat = geo_data[0]
        lat, lon = tempat["latitude"], tempat["longitude"]
        nama_resmi = f"{tempat.get('name')}, {tempat.get('admin1', '')}, {tempat.get('country', '')}".strip(", ")

        wx_res = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "Asia/Jakarta",
                "forecast_days": 2,
            },
            timeout=8.0,
        )
        wx = wx_res.json()
        curr = wx.get("current", {})
        daily = wx.get("daily", {})

        kondisi_sekarang = WMO_CODES.get(curr.get("weather_code", -1), "Berawan")
        prakiraan = []
        for i, tgl in enumerate(daily.get("time", [])):
            prakiraan.append({
                "tanggal": tgl,
                "kondisi": WMO_CODES.get(daily["weather_code"][i], "Berawan"),
                "suhu_min_c": daily["temperature_2m_min"][i],
                "suhu_max_c": daily["temperature_2m_max"][i],
                "peluang_hujan_persen": daily["precipitation_probability_max"][i],
            })

        return {
            "status": "berhasil",
            "lokasi": nama_resmi,
            "cuaca_saat_ini": {
                "kondisi": kondisi_sekarang,
                "suhu_c": curr.get("temperature_2m"),
                "terasa_seperti_c": curr.get("apparent_temperature"),
                "kelembapan_persen": curr.get("relative_humidity_2m"),
                "kecepatan_angin_kmh": curr.get("wind_speed_10m"),
            },
            "prakiraan_harian": prakiraan,
        }
    except Exception as e:
        return {"status": "gagal", "pesan": f"Gagal mengambil data cuaca: {e}"}

def cari_web(query: str, max_results: int = 5) -> dict:
    """Mencari informasi & berita terbaru di internet secara gratis (DuckDuckGo + Google News)."""
    hasil = []

    # Lapis 1: DuckDuckGo Web Search (HTML)
    try:
        res = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers=HEADERS,
            timeout=10.0,
            follow_redirects=True,
        )
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, "html.parser")
            for item in soup.select(".result")[:max_results]:
                judul_el = item.select_one(".result__a")
                cuplikan_el = item.select_one(".result__snippet")
                if judul_el:
                    hasil.append({
                        "sumber": "Web",
                        "judul": judul_el.get_text(strip=True),
                        "url": judul_el.get("href", ""),
                        "ringkasan": cuplikan_el.get_text(strip=True) if cuplikan_el else "",
                    })
    except Exception as e:
        print(f"[WebSearch DDG Warning] {e}")

    # Lapis 2: Google News RSS Indonesia
    if len(hasil) < 3:
        try:
            rss_url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=id&gl=ID&ceid=ID:id"
            news_res = httpx.get(rss_url, headers=HEADERS, timeout=8.0, follow_redirects=True)
            if news_res.status_code == 200:
                root = ET.fromstring(news_res.text)
                for item in root.findall(".//item")[:max_results]:
                    judul = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    tanggal = (item.findtext("pubDate") or "").strip()
                    if judul:
                        hasil.append({
                            "sumber": "Google News",
                            "judul": judul,
                            "url": link,
                            "ringkasan": f"Dipublikasikan: {tanggal}" if tanggal else "",
                        })
        except Exception as e:
            print(f"[WebSearch GoogleNews Warning] {e}")

    if not hasil:
        return {"status": "kosong", "query": query, "pesan": "Tidak ditemukan hasil pencarian yang relevan."}

    return {"status": "berhasil", "query": query, "hasil": hasil[:max_results]}