"""Cek kebocoran rahasia bisnis untuk konten publik (SEC-01, audit 05/12/2026).
Daftar nama mitra/master agent TIDAK ada di repo publik (tidak juga sebagai hash). Sumber saat runtime:
  - env TEG_CONFIDENTIAL_TERMS (GitHub Actions secret; frasa dipisah baris baru, koma atau titik koma), atau
  - env TEG_CONFIDENTIAL_TERMS_FILE (path file privat, mis. ../teg-internal/secrets/confidential-terms.txt).
FAIL CLOSED: bila daftar tidak tersedia, semua teks dianggap bocor (konten tidak diterbitkan)."""
import os, re

GENERIC = re.compile(r"potongan\s+agen|komisi\s+agen|agent\s+commission|master\s+agent|harga\s+agen|agent\s+price|special\s+price\s+agent", re.I)


def terms():
    raw = os.environ.get('TEG_CONFIDENTIAL_TERMS') or ''
    f = os.environ.get('TEG_CONFIDENTIAL_TERMS_FILE')
    if not raw and f and os.path.isfile(f):
        raw = open(f, encoding='utf-8').read()
    out = []
    for t in re.split(r'[\n,;]+', raw):
        t = t.strip().lower()
        if t and not t.startswith('#'):
            out.append(t)
    return out


def available():
    return bool(terms())


def leaks(text):
    text = str(text or '')
    if GENERIC.search(text):
        return True
    ts = terms()
    if not ts:
        return True  # fail closed: private validation unavailable
    low = ' ' + ' '.join(re.findall(r"[a-z0-9]+", text.lower())) + ' '
    return any(' ' + ' '.join(re.findall(r"[a-z0-9]+", t)) + ' ' in low for t in ts)


class _Secret:
    """Drop-in for the old SECRET regex: SECRET.search(text) -> truthy when text leaks (or validation unavailable)."""
    def search(self, text):
        return leaks(text) or None


SECRET = _Secret()
