"""Cek kebocoran rahasia bisnis untuk konten publik (dipakai build_updates.py & program_posts.py).
Nama mitra/master agent TIDAK ditulis di repo publik: hanya sidik sha256[:16] dari frasa huruf kecil 1-3 kata.
Menambah nama: hitung hashlib.sha256('nama huruf kecil'.encode()).hexdigest()[:16] lalu tambahkan ke HASHES."""
import hashlib, re

HASHES = set(['029d2ab4c8956349', '09d7e519c5f3dcc4', '229a4b0753f710dd', '37360d78ab43a3fd', '4785977e0e0c03ef', '5fd2a7bd5a6d0270', '70b50f3421e61463', '76cfec1c272a6aa7', '813218b48346d249', 'e6ac4caa83d14c04', 'ecd14c1083a27c48'])
GENERIC = re.compile(r"potongan\s+agen|komisi\s+agen|agent\s+commission|master\s+agent|harga\s+agen|agent\s+price|special\s+price\s+agent", re.I)


def leaks(text, hashes=None):
    text = str(text or '')
    if GENERIC.search(text):
        return True
    hs = HASHES if hashes is None else hashes
    w = re.findall(r"[a-z0-9]+", text.lower())
    for n in (1, 2, 3):
        for i in range(len(w) - n + 1):
            if hashlib.sha256(' '.join(w[i:i + n]).encode()).hexdigest()[:16] in hs:
                return True
    return False


class _Secret:
    """Drop-in for the old SECRET regex: SECRET.search(text) -> truthy when text leaks."""
    def search(self, text):
        return leaks(text) or None


SECRET = _Secret()
