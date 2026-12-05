"""AP-07 (audit 04/12/2026): regresi generator postingan program. Jalankan: python3 tests/test_program_posts.py
Bagian A (15 kasus asli): cek aritmetika pricelist derive_price() - logika lama dipertahankan.
Bagian B (audit 05/12/2026): pricing_record() wajib catatan harga RESMI terverifikasi + consistent() (periode, tahun, CTA, rahasia).
Bagian C: render poster sungguhan + OCR dibanding caption. Fail closed = None/False."""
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
        pr = P.derive_price(r)
        got = None if pr is None else (pr['period'], pr['amount'])
        good = got == exp
        if good and pr and r['level'] in P.HE_LEVELS:
            good = pr['period'] != 'term'  # annual/4 never shown as per-term for higher education
        ok += good
        print(('PASS' if good else 'FAIL'), name, '->', got)
    neg = []
    total = len(CASES); passed = ok
    print(f'A: {passed}/{total} PASS')
    b_ok, b_n = part_b()
    c_ok, c_n = part_c()
    print(f'TOTAL {passed + b_ok}/{total + b_n} PASS (+ render/OCR {c_ok}/{c_n})')
    return passed == total and b_ok == b_n and c_ok == c_n


import copy, datetime as _dt
TODAY = _dt.date(2026, 12, 5)
UT = row(school='University of Tasmania (UTAS)', program='Bachelor of Nursing', level='Bachelor', period='Term', tuition=10737.5, annual=42950, side='Offshore')
REC = {'id': 'utas', 'provider': 'University of Tasmania (UTAS)', 'program': 'Bachelor of Nursing', 'campuses': ['Sydney'], 'side': 'Offshore',
       'currency': 'AUD', 'amount': 42950, 'billing_period': 'tahun', 'annual_amount': 42950, 'academic_year': 2027, 'price_type': 'official',
       'source_url': 'https://www.utas.edu.au/courses/h3o', 'source_ref': 'International tab: 2027 annual international student tuition fee', 'official_domains': ['utas.edu.au'], 'verified_at': '2026-12-04', 'valid_from': '2026-12-04', 'valid_to': '2027-12-31', 'status': 'verified'}


def rec(**kw):
    r = copy.deepcopy(REC); r.update(kw); return r


def good_texts(pr):
    cap = f"🔥 S1 Kesehatan & Keperawatan di Sydney mulai {pr['hero']}/{pr['period']} (biaya kuliah internasional {pr['year']})! ... {P.CTA}"
    per_line = f"per tahun · biaya internasional {pr['year']}"
    return cap, per_line, P.CTA


def part_b():
    import os as _o
    _o.environ.setdefault('TEG_CONFIDENTIAL_TERMS', 'contoh mitra rahasia')
    res = []
    pr = P.pricing_record(UT, TODAY, [REC])
    res.append(('B00 verified official record -> AUD 42.950 per tahun, 2027', pr is not None and pr['amount'] == 42950 and pr['period'] == 'tahun' and pr['year'] == 2027))
    cap, pl, ft = good_texts(pr)
    res.append(('B00b correct poster/caption accepted', P.consistent(pr, cap, pr['hero'], pl, UT, ft)))
    res.append(('B01 arithmetically consistent but unsourced annual price -> HOLD', P.pricing_record(UT, TODAY, []) is None))
    res.append(('B01b record without https source -> HOLD', P.pricing_record(UT, TODAY, [rec(source_url='')]) is None))
    res.append(('B01c pricelist differs from official -> HOLD', P.pricing_record(dict(UT, tuition=8000, annual=32000), TODAY, [REC]) is None))
    res.append(('B02 same amount, wrong caption period (/semester) -> reject', not P.consistent(pr, cap.replace('/tahun', '/semester'), pr['hero'], pl, UT, ft)))
    res.append(('B02b same amount, poster period wrong (per term) -> reject', not P.consistent(pr, cap, pr['hero'], pl.replace('per tahun', 'per term'), UT, ft)))
    res.append(('B03 wrong academic year in caption (2026) -> reject', not P.consistent(pr, cap.replace('2027', '2026'), pr['hero'], pl, UT, ft)))
    res.append(('B03b record without academic year -> HOLD', P.pricing_record(UT, TODAY, [rec(academic_year=None)]) is None))
    res.append(('B04 expired price/promotion record (valid_to < today) -> HOLD', P.pricing_record(UT, TODAY, [rec(valid_to='2026-11-30')]) is None))
    res.append(('B04b record not yet valid -> HOLD', P.pricing_record(UT, TODAY, [rec(valid_from='2027-01-01')]) is None))
    res.append(('B05 conditional scholarship price (not official tuition) -> HOLD', P.pricing_record(UT, TODAY, [rec(price_type='scholarship_conditional')]) is None))
    res.append(('B05b unverified/pending record -> HOLD', P.pricing_record(UT, TODAY, [rec(status='pending')]) is None))
    gw = row(school='Greenwich College', program='Diploma of Business', level='Diploma', period='Term', tuition=2000, annual=12000, side='Offshore', note='rata-rata: 6; Term Greenwich ±8-9 minggu')
    res.append(('B06 Greenwich special schedule without official record -> HOLD', P.pricing_record(gw, TODAY, [REC]) is None))
    res.append(('B07 missing CTA in caption -> reject', not P.consistent(pr, cap.replace(P.CTA, ''), pr['hero'], pl, UT, ft)))
    res.append(('B07b missing CTA on poster footnote -> reject', not P.consistent(pr, cap, pr['hero'], pl, UT, '*Perkiraan.')))
    import os as _os
    saved = _os.environ.get('TEG_CONFIDENTIAL_TERMS')
    _os.environ['TEG_CONFIDENTIAL_TERMS'] = 'contoh mitra rahasia'  # synthetic test term; real list lives in a private secret
    leak_ok = not P.consistent(pr, cap + ' komisi 30%', pr['hero'], pl, UT, ft) and not P.consistent(pr, cap + ' via Contoh Mitra Rahasia', pr['hero'], pl, UT, ft) and P.consistent(pr, cap, pr['hero'], pl, UT, ft)
    del _os.environ['TEG_CONFIDENTIAL_TERMS']
    fail_closed = not P.consistent(pr, cap, pr['hero'], pl, UT, ft)  # no private list available -> reject
    if saved is not None: _os.environ['TEG_CONFIDENTIAL_TERMS'] = saved
    else: _os.environ['TEG_CONFIDENTIAL_TERMS'] = 'contoh mitra rahasia'
    res.append(('B08 confidential leakage (komisi / partner name from private list) -> reject; list unavailable -> fail closed', leak_ok and fail_closed))
    res.append(('B09 non-finite / invalid numbers -> HOLD', all(P.pricing_record(dict(UT, tuition=t), TODAY, [REC]) is None for t in (float('nan'), float('inf'), -1, 0, '10737.5', None)) and P.pricing_record(UT, TODAY, [rec(amount=float('nan'))]) is None))
    res.append(('B10 wrong campus (Hobart record, Sydney post) -> HOLD', P.pricing_record(UT, TODAY, [rec(campuses=['Hobart'])]) is None))
    res.append(('B11 onshore record for offshore post -> HOLD', P.pricing_record(UT, TODAY, [rec(side='Onshore')]) is None))
    res.append(('B12 verified_at not a real date -> HOLD', P.pricing_record(UT, TODAY, [rec(verified_at='2026-13-40')]) is None))
    res.append(('B13 verified_at in the future -> HOLD', P.pricing_record(UT, TODAY, [rec(verified_at='2026-12-31')]) is None))
    res.append(('B14 source not on provider official domain -> HOLD', P.pricing_record(UT, TODAY, [rec(source_url='https://www.agent-portal.example/utas')]) is None))
    res.append(('B15 missing source reference -> HOLD', P.pricing_record(UT, TODAY, [rec(source_ref='')]) is None))
    res.append(('B16 conflicting fee year (biaya 2026 + 2027) -> reject', not P.consistent(pr, cap + ' biaya kuliah 2026 lebih murah', pr['hero'], pl, UT, ft)))
    res.append(('B17 confidential term only on poster text -> reject', not P.consistent(pr, cap, pr['hero'], pl, UT, ft, 'S1 NURSING via Contoh Mitra Rahasia')))
    for n, g in res:
        print('PASS' if g else 'FAIL', n)
    return sum(g for _, g in res), len(res)


def part_c():
    """B10 (audit list #10): render the real poster with the production card renderer and OCR it; hero, period, year,
    program and CTA on the poster must equal the caption."""
    import os, subprocess, tempfile
    try:
        import make_social_cards as M
    except Exception as e:
        print('SKIP render (import):', e); return 0, 1
    pr = P.pricing_record(UT, TODAY, [REC])
    cap, pl, ft = good_texts(pr)
    spec = {'headline': 'S1 KESEHATAN & KEPERAWATAN DI SYDNEY', 'hero': pr['hero'], 'info': [pl, UT['program'] + ' · 3 tahun', UT['school']], 'footnote': ft, 'topic': 'health'}
    import urllib.parse
    tmp = tempfile.mkdtemp(prefix='render-test-'); M.OUT = tmp  # never write test cards into the published folder
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    state = {f: open(os.path.join(root, f), 'rb').read() for f in ('data/social-log.json', 'social/library/recent.json', 'social/music-recent.json') if os.path.exists(os.path.join(root, f))}
    out = M.make_card('promo', 'S1 Kesehatan & Keperawatan di Sydney mulai ' + pr['hero'] + '/tahun', 'test-utas-render', country='AU', provider=UT['school'], spec=spec)
    for f, b in state.items():  # renderer updates rotation state files; restore them (test must not change the repo)
        open(os.path.join(root, f), 'wb').write(b)
    path = os.path.join(tmp, urllib.parse.unquote(str(out).rsplit('/', 1)[-1])) if out else None
    if not path or not os.path.exists(path):
        print('FAIL render: no file', out); return 0, 1
    from PIL import Image
    big = os.path.join(tmp, 'ocr.png'); im = Image.open(path).convert('L'); im.resize((im.width * 2, im.height * 2)).save(big)
    txt = ' '.join(subprocess.run(['tesseract', big, '-', '-l', 'eng+ind', '--psm', m], capture_output=True, text=True).stdout for m in ('3', '11'))
    flat = ' '.join(txt.split()).lower()
    # hero line: the condensed display font is misread by general OCR (5->9); locate the 'AUD' word box, crop that line
    # and re-read it with a currency/digit whitelist (the exact rendered pixels, not the spec).
    binp = os.path.join(tmp, 'bin.png'); Image.open(big).point(lambda v: 0 if v < 80 else 255).save(binp)
    tsv = subprocess.run(['tesseract', binp, '-', '--psm', '11', 'tsv'], capture_output=True, text=True).stdout.splitlines()
    hero_txt = ''
    for ln in tsv[1:]:
        c = ln.split('\t')
        if len(c) >= 12 and c[11].strip() in ('AUD', 'NZD'):
            x, y, w, h = (int(v) for v in c[6:10])
            for th, sc in ((80, 0.5), (100, 0.5), (80, 1)):
                crop = Image.open(big).crop((max(0, x - 20), max(0, y - h // 3), min(Image.open(big).width, x + w * 6), y + h + h // 3))
                crop = crop.point(lambda v, th=th: 0 if v < th else 255).resize((max(1, int(crop.width * sc)), max(1, int(crop.height * sc))))
                p2 = os.path.join(tmp, 'hero.png'); crop.save(p2)
                hero_txt = subprocess.run(['tesseract', p2, '-', '--psm', '7', '-c', 'tessedit_char_whitelist=AUDNZ 0123456789.'], capture_output=True, text=True).stdout.strip()
                if pr['hero'] in hero_txt:
                    break
            break
    flat += ' ' + hero_txt.lower()
    checks = [('hero AUD 42.950 on poster', '42.950' in flat or '42,950' in flat or '42950' in flat.replace(' ', '')), ('per tahun on poster', 'per tahun' in flat), ('2027 on poster', '2027' in flat),
              ('program name on poster', 'bachelor of nursing' in flat), ('CTA on poster', 'download app talented' in flat),
              ('no per term on poster', 'per term' not in flat), ('caption has same hero/period/year', pr['hero'] + '/tahun' in cap and '2027' in cap)]
    for n, g in checks:
        print('PASS' if g else 'FAIL', 'C', n)
    print('render file:', path)
    return sum(g for _, g in checks), len(checks)


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
