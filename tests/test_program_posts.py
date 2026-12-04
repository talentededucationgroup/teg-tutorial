"""AP-07 (audit 04/12/2026): regresi generator postingan program. Jalankan: python3 tests/test_program_posts.py
Setiap kasus: catatan harga terstruktur (pricing_record) + cek poster == caption (consistent). Fail closed = None."""
import os, sys, datetime, re
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import program_posts as P

BASE = dict(country='AU', currency='AUD', city='Sydney', side='Offshore', field='Health & Nursing', duration='3 years')


def row(**kw):
    r = dict(BASE); r.update(kw); return r


CASES = [
    # id, row, expected (None = ditahan) atau (period, amount)
    ('T01 UTAS Bachelor per term = annual/4 -> per tahun 42.950', row(school='University of Tasmania', level='Bachelor', period='Term', tuition=10737.5, annual=42950), ('tahun', 42950)),
    ('T02 WSU Bachelor 8.531,25/term -> per tahun 34.125', row(school='Western Sydney University', level='Bachelor', period='Term', tuition=8531.25, annual=34125), ('tahun', 34125)),
    ('T03 Torrens MBA 9.000/term -> per tahun 36.000', row(school='Torrens University Australia', level='Master', period='Term', tuition=9000, annual=36000), ('tahun', 36000)),
    ('T04 Non-university HE (Kaplan-style) Bachelor per term -> per tahun', row(school='Example Business School', level='Bachelor', period='Term', tuition=7500, annual=30000), ('tahun', 30000)),
    ('T05 HE per term NOT annual/4 -> ditahan', row(school='Example Institute of Higher Education', level='Master', period='Term', tuition=3850, annual=33000), None),
    ('T06 Trimester official (x3) -> per trimester', row(school='Kaplan Business School', level='Bachelor', period='Trimester', tuition=7248, annual=21744), ('trimester', 7248)),
    ('T07 Trimester mismatch -> ditahan', row(school='X College', level='Bachelor', period='Trimester', tuition=7800, annual=15000), None),
    ('T08 Semester official (x2) -> per semester', row(school='Charles Sturt University', level='Bachelor', period='Semester', tuition=18048, annual=36096), ('semester', 18048)),
    ('T09 VET per term (x4) -> per term tetap', row(school='Example College', level='Diploma', period='Term', tuition=2500, annual=10000), ('term', 2500)),
    ('T10 Periode kosong -> ditahan (dulu default term)', row(school='X', level='Bachelor', period='', tuition=9000, annual=36000), None),
    ('T11 Periode Unit -> ditahan', row(school='X', level='Master', period='Unit', tuition=4100, annual=32800), None),
    ('T12 Mata uang salah (USD untuk AU) -> ditahan', row(school='X University', level='Bachelor', period='Year', tuition=40000, annual=40000, currency='USD'), None),
    ('T13 Tuition kosong / nol -> ditahan', row(school='X University', level='Bachelor', period='Term', tuition=0, annual=36000), None),
    ('T14 NZ per tahun NZD -> per tahun', row(school='Massey University', level='Master', period='Year', tuition=47490, annual=47490, country='NZ', currency='NZD', city='Auckland'), ('tahun', 47490)),
    ('T15 Kursus pendek biaya seluruh program -> program', row(school='X College', level='Certificate IV', period='Kursus', tuition=6000, annual=6000, programTotal=6000), ('program', 6000)),
]


def run():
    ok = 0
    for name, r, exp in CASES:
        pr = P.pricing_record(r)
        got = None if pr is None else (pr['period'], pr['amount'])
        good = got == exp
        # consistency: build the same strings the generator builds and check poster == caption
        if good and pr:
            hero = pr['hero']
            per = pr['period']
            cap = f"🔥 S1 Test mulai {hero}/{per}! ..."
            per_line = (f"seluruh program · 3 tahun" if per == 'program' else f"per {per} · ± {pr['currency']} {P.money(pr['annual'])}/tahun" if per != 'tahun' else "per tahun · 3 tahun")
            good = P.consistent(pr, cap, hero, per_line, r)
            # annual / 4 must never appear as a per-term price for higher education
            if r['level'] in P.HE_LEVELS:
                good = good and not re.search(r'/term|per term', cap + per_line)
        ok += good
        print(('PASS' if good else 'FAIL'), name, '->', got)
    # negative consistency checks
    pr = P.pricing_record(CASES[1][1])
    neg = [not P.consistent(pr, 'mulai AUD 8.531/term', pr['hero'], 'per tahun · 4 tahun', CASES[1][1]),
           not P.consistent(pr, f"mulai {pr['hero']}/tahun", 'AUD 99', 'per tahun', CASES[1][1]),
           not P.consistent(pr, f"mulai {pr['hero']}/tahun per term", pr['hero'], 'per tahun', CASES[1][1])]
    for i, n in enumerate(neg, 1):
        print(('PASS' if n else 'FAIL'), f'N{i} inconsistent poster/caption rejected')
    total = len(CASES) + len(neg); passed = ok + sum(neg)
    print(f'{passed}/{total} PASS')
    return passed == total


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
