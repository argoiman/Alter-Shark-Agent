import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

def cari_web(query: str, max_results: int = 5) -> dict:
    """Mencari informasi terbaru di internet secara gratis (DuckDuckGo HTML + fallback Wikipedia)."""
    hasil = []

    # Lapis 1: DuckDuckGo HTML Lite (tanpa API key)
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
                        "judul": judul_el.get_text(strip=True),
                        "url": judul_el.get("href", ""),
                        "ringkasan": cuplikan_el.get_text(strip=True) if cuplikan_el else "",
                    })
    except Exception as e:
        print(f"[WebSearch DDG Warning] {e}")

    # Lapis 2: Fallback ke Wikipedia Bahasa Indonesia jika DDG dibatasi IP cloud
    if not hasil:
        try:
            wiki_res = httpx.get(
                "https://id.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "format": "json",
                    "srlimit": max_results,
                },
                headers=HEADERS,
                timeout=8.0,
            )
            for item in wiki_res.json().get("query", {}).get("search", []):
                clean_snippet = BeautifulSoup(item.get("snippet", ""), "html.parser").get_text()
                hasil.append({
                    "judul": item.get("title", ""),
                    "url": f"https://id.wikipedia.org/wiki/{item.get('title', '').replace(' ', '_')}",
                    "ringkasan": clean_snippet,
                })
        except Exception as e:
            print(f"[WebSearch Wiki Warning] {e}")

    if not hasil:
        return {"status": "kosong", "query": query, "pesan": "Tidak ditemukan hasil pencarian yang relevan."}

    return {"status": "berhasil", "query": query, "hasil": hasil}