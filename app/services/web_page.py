"""Membaca isi halaman web publik. Alamat internal ditolak."""
import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.services.web_search import HEADERS


def _public(url: str) -> bool:
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(f[4][0]).is_global for f in found)


def read(url: str) -> dict:
    for _ in range(4):                      # pengalihan diperiksa satu per satu
        if not _public(url):
            return {"status": "gagal", "pesan": "Alamat itu tidak bisa dibuka."}
        res = httpx.get(url, headers=HEADERS, timeout=10.0, follow_redirects=False)
        if res.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, res.headers.get("location", ""))
            continue
        kind = res.headers.get("content-type", "")
        if res.status_code != 200 or not ("text" in kind or "json" in kind):
            return {"status": "gagal", "pesan": "Halaman tidak bisa dibaca."}
        soup = BeautifulSoup(res.text[:1_500_000], "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
            tag.decompose()
        return {"status": "berhasil", "url": url, "isi": " ".join(soup.get_text(" ").split())[:8000]}
    return {"status": "gagal", "pesan": "Terlalu banyak pengalihan."}
