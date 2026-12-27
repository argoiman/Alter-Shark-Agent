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

    # Lapis 2: Google News RSS Indonesia (Sangat akurat untuk berita terkini, cuaca, & update harian)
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