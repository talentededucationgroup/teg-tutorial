"""Promo jurusan otomatis untuk autopost (pemilik 23/11/2026; 10/12/2026 STAGING: di mode enforce HANYA provider
whitelist privat - HE_DIRECT, COLLEGE_STUDENTS, HIGH_DEMAND terverifikasi - lihat scripts/autopost_policy.py): kurangi beasiswa, perbanyak promo jurusan
Bachelor & Master Australia, kadang VET, dan jurusan yang dibutuhkan di Australia.
Data: pricelist publik https://pricelist.talentededucationgroup.com/pricelist-data.json.gz (harga siswa, tanpa data internal).
Rotasi deterministik per tanggal (tidak mengulang sekolah dalam 14 hari)."""
import datetime, gzip, json, re as _re, urllib.parse, urllib.request

SRC = 'https://pricelist.talentededucationgroup.com/pricelist-data.json.gz'
SITE = 'https://pricelist.talentededucationgroup.com'
FIELDS = ['Business & Management', 'IT, Data & Cyber Security', 'Accounting & Finance', 'Health & Nursing',
          'Hospitality, Cookery & Tourism', 'Construction, Engineering & Trades', 'Education & Training',
          'Design, Media & Arts', 'Community Services & Early Childhood', 'Science & Environment', 'Law & Criminology']
# Jobs and Skills Australia, 2025 Occupation Shortage List: kesehatan, pendidikan, konstruksi/trades, engineering masih kekurangan tenaga.
SHORTAGE = ['Health & Nursing', 'Community Services & Early Childhood', 'Construction, Engineering & Trades', 'Education & Training']
FID = {'Business & Management': 'Bisnis & Manajemen', 'IT, Data & Cyber Security': 'IT, Data & Cyber Security',
       'Accounting & Finance': 'Akuntansi & Keuangan', 'Health & Nursing': 'Kesehatan & Keperawatan',
       'Hospitality, Cookery & Tourism': 'Hospitality, Cookery & Pariwisata', 'Construction, Engineering & Trades': 'Konstruksi, Teknik & Trades',
       'Education & Training': 'Pendidikan & Mengajar', 'Design, Media & Arts': 'Desain, Media & Seni',
       'Community Services & Early Childhood': 'Early Childhood & Community Services', 'Science & Environment': 'Sains & Lingkungan',
       'Law & Criminology': 'Hukum & Kriminologi'}
HOLD_PROGRAMS = []  # (sekolah, program, sisi)
VET = ('Certificate III', 'Certificate IV', 'Diploma', 'Advanced Diploma')
PER = {'Kursus': 'program', 'Course': 'program', 'Term': 'term', 'Trimester': 'trimester', 'Semester': 'semester', 'Unit': 'unit', 'Tahun': 'tahun', 'Year': 'tahun'}
# foto topik per bidang (social/library/topic-<x>); bila library belum ada -> topik kampus 'school'
TOPIC = {'Health & Nursing': 'health', 'Hospitality, Cookery & Tourism': 'cookery', 'IT, Data & Cyber Security': 'it',
         'Construction, Engineering & Trades': 'construction', 'Business & Management': 'business', 'Accounting & Finance': 'business',
         'Community Services & Early Childhood': 'childcare', 'Education & Training': 'childcare'}


def topic_for(field, day, slot, country='AU'):
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    from social_photos import library_files
    have = lambda t: bool(library_files('topic-' + t))  # QA 29/11/2026: foto 'blocked' di credits.json tidak dihitung
    opts = [t for t in (TOPIC.get(field), 'school') if t and have(t)]  # QA 27/11/2026: foto kota umum bisa beda kota (Perth untuk Melbourne)
    if not opts:
        return 'school'
    return opts[(day.toordinal() + (slot == 'b')) % len(opts)]


NZ_CITIES = ['Auckland', 'Wellington', 'Hamilton', 'Dunedin', 'Palmerston North', 'Invercargill', 'Christchurch']
NZ_VET = ('Diploma', 'Certificate (NZ/negara lain)', 'Certificate IV', 'Graduate Diploma (NZ, Level 7)')
# QA 27/11/2026: harga di pricelist belum cocok dengan harga resmi / belum ada bukti promo -> jangan dipromosikan
# di sosmed sampai pemilik mengonfirmasi (pricelist sendiri tidak diubah). Hapus nama dari daftar setelah terverifikasi.
HOLD_SCHOOLS = ('Australian Agribusiness Institute', 'Australian Business Institute', 'Leaders Institute',
                'Asia Pacific International College', 'Albright Institute of Business and Language',
                # QA 29/11/2026 (program:2026-11-27:a TOLAK): MBA AIAT di pricelist AUD 3.750/term (±15.000/tahun) vs resmi
                # AUD 48.000/2 tahun (±24.000/tahun) - hold sampai harga resmi diterapkan 29/11/2026
                'Australian Institute of Advanced Technologies',
                # QA 04/12/2026 (program:2026-12-03:a REVISI) + audit AP-06 05/12/2026: CIHE Master di pricelist AUD 3.850-4.125/term
                # (±15.400-16.500/tahun) vs fee resmi 2026 v1.1 AUD 33.000/kursus 1,5 tahun (±22.000/tahun) - tahan sampai pricelist dikoreksi
                'CIHE Australia', 'Crown Institute of Higher Education')
# QA 29/11/2026 (program:2026-11-29:b): ECA CHS Health Management di pricelist AUD 7.800/trimester vs resmi 2026/2027
# AUD 8.200/trimester (AUD 4.100/unit). Generator membaca pricelist-data.json.gz terbaru, jadi program ini otomatis
# tampil lagi begitu harga >= batas di bawah diterapkan; sampai itu ditahan. (sekolah, kata di program, tuition minimum)
HOLD_UNTIL_PRICE = [('ECA College of Health Sciences', 'Health Management', 8200)]
# QA 29/11/2026: Health (Services) Management / Health Administration bukan program keperawatan -> masuk
# 'Business & Management' dengan judul 'Manajemen Kesehatan' dan foto umum kampus (bukan foto perawat)
HEALTH_MGMT = _re.compile(r'\bhealth\s+(services?\s+)?(management|administration|leadership)\b|\bhealthcare\s+management\b', _re.I)
CITIES = ['Sydney', 'Melbourne', 'Brisbane', 'Perth', 'Adelaide', 'Canberra', 'Gold Coast', 'Hobart', 'Darwin']


def _policy():
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import autopost_policy as AP
    try:
        cfg = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'social-autopost.json'), encoding='utf-8'))
    except (OSError, ValueError):
        cfg = {}
    return AP, AP.policy_enforced(cfg)


def whitelist_filter(rows, wl=None, today=None):
    """Pemilik 10/12/2026 (STAGING, aktif hanya di mode enforce): hanya provider yang eligible di whitelist PRIVAT
    (secret TEG_AUTOPOST_WHITELIST): HE_DIRECT / COLLEGE_STUDENTS / HIGH_DEMAND (jalur aplikasi terverifikasi).
    Menambahkan 'wl_cat' untuk prioritas. Tanpa whitelist = tidak ada baris (fail closed)."""
    AP, _ = _policy()
    wl = wl if wl is not None else AP.load_whitelist()
    today = today or datetime.date.today()
    out = []
    for r in rows:
        c = AP.eligible_category(r.get('school'), wl, today)
        if c:
            out.append(dict(r, wl_cat=c))
    return out


WL_RANK = {'HE_DIRECT': 0, 'COLLEGE_STUDENTS': 1, 'HIGH_DEMAND': 2}


def load():
    req = urllib.request.Request(SRC, headers={'User-Agent': 'TalentedAutopost/1.0'})
    raw = urllib.request.urlopen(req, timeout=60).read()
    try:
        raw = gzip.decompress(raw)
    except OSError:
        pass
    d = json.loads(raw)['student']
    out = []
    for r in d['courses']:
        if r.get('side') != 'Offshore' or r.get('country') not in ('AU', 'NZ') or r.get('suspended') or r.get('expired'):
            continue
        if not r.get('tuition') or not r.get('annual') or r.get('city') not in (CITIES if r['country'] == 'AU' else NZ_CITIES):
            continue
        p = str(r.get('program') or '')
        if any(h.lower() in str(r.get('school') or '').lower() for h in HOLD_SCHOOLS):
            continue
        if any(h[0].lower() in str(r.get('school') or '').lower() and h[1].lower() in p.lower() and (r.get('tuition') or 0) < h[2]
               for h in HOLD_UNTIL_PRICE):
            continue
        if r.get('field') == 'Health & Nursing' and HEALTH_MGMT.search(p) and not _re.search(r'nurs|midwi', p, _re.I):
            r = dict(r, field='Business & Management', subfield='Health Management')
        # QA 27/11/2026 (AIH Master of Research): harga per unit -> estimasi per tahun tidak andal; program riset bukan target promo
        if str(r.get('period') or '').split(' ')[0] == 'Unit' or 'research' in p.lower():
            continue
        # QA 27/11/2026 (KOI MBA): tuition per periode harus cocok dengan estimasi per tahun (trimester ~3x, semester ~2x)
        per0 = str(r.get('period') or '').split(' ')[0]
        k_ = {'Trimester': 3, 'Semester': 2}.get(per0)
        if k_ and r.get('tuition') and abs(r['annual'] / r['tuition'] - k_) > 0.5:
            continue
        if '+' in p or len(p) > 80 or '(' in p and '$' in p:
            continue  # paket / nama panjang: kurang jelas untuk postingan
        # QA 28/11/2026 (Wintec Certificate in Exercise): program sport/exercise jangan dipromosikan sebagai 'Kesehatan & Keperawatan'
        if r.get('field') == 'Health & Nursing' and _re.search(r'\bsport|exercise|fitness|recreation', p, _re.I) and not _re.search(r'physio|clinical', p, _re.I):
            continue
        # QA 28/11/2026 (KCBT Dip of Business): harga yang masih 'perlu dikonfirmasi' / estimasi CRICOS tidak dipromosikan di sosmed
        if _re.search(r'konfirmasi|estimasi register', str(r.get('note') or ''), _re.I) or any(h[0] in str(r.get('school')) and h[1] == p and h[2] == r.get('side') for h in HOLD_PROGRAMS):
            continue
        # kursus dibayar sekali (period 'Kursus') & < 12 bulan: estimasi per tahun menyesatkan -> pakai biaya seluruh program
        if per0 in ('Kursus', 'Course') and (r.get('durationMonths') or 12) < 12:
            r = dict(r, annual=r.get('totalTuition') or r['tuition'], programTotal=r.get('totalTuition') or r['tuition'])
        out.append(r)
    return whitelist_filter(out) if _policy()[1] else out


import re as _re
def dur_id(t):
    t = str(t or '')
    for a, b in (('years', 'tahun'), ('year', 'tahun'), ('months', 'bulan'), ('month', 'bulan'), ('weeks', 'minggu'), ('week', 'minggu')):
        t = _re.sub(r'\b' + a + r'\b', b, t, flags=_re.I)
    return t


def money(n):
    return f"{n:,.0f}".replace(',', '.')


def slots(day):
    """Rencana per tanggal: slot A setiap hari (Bachelor/Master bergantian, Sabtu VET), slot B tiap 2 hari = jurusan dibutuhkan."""
    o = day.toordinal()
    a_level = 'VET' if day.weekday() == 5 else ('Bachelor' if o % 2 == 0 else 'Master')
    plan = [('a', a_level, FIELDS[(o // 2) % len(FIELDS)], CITIES[o % 5])]
    if o % 2 == 1:
        lv = ['Bachelor', 'VET', 'Master'][(o // 2) % 3]
        plan.append(('b', lv, SHORTAGE[(o // 2) % len(SHORTAGE)], CITIES[(o // 2) % 4]))
    elif day >= datetime.date(2026, 11, 24):  # pemilik 23/11/2026: fokus Australia & New Zealand -> selang sehari promo jurusan New Zealand
        lv = ['Bachelor', 'Master', 'VET'][(o // 2) % 3]
        plan.append(('n', lv, FIELDS[(o // 2 + 3) % len(FIELDS)], NZ_CITIES[(o // 2) % 3]))
    return plan


def pick(rows, level, field, city, used, ok=None):
    """ok: predikat tambahan (mis. harga resmi terverifikasi) supaya slot tidak kosong karena baris pertama ditahan.
    Prioritas (pemilik 10/12/2026): sekolah HE partner dulu, lalu college dengan siswa, lalu termurah."""
    vet = NZ_VET + VET if city in NZ_CITIES else VET
    lv = (lambda r: r['level'] in vet) if level == 'VET' else (lambda r: r['level'] == level)
    cities = NZ_CITIES if city in NZ_CITIES else CITIES
    for c in [city] + [x for x in cities if x != city]:
        cand = [r for r in rows if lv(r) and r['field'] == field and r['city'] == c and r['school'] not in used and (ok is None or ok(r))]
        if cand:
            promo = [r for r in cand if 'promo' in str(r.get('note', '')).lower() or (r.get('scholarship') or {}).get('type') not in (None, 'Tidak ada')]
            pool = promo if promo and min(x['annual'] for x in promo) <= 1.3 * min(x['annual'] for x in cand) else cand
            return sorted(pool, key=lambda r: (WL_RANK.get(r.get('wl_cat'), 3), r['annual'], r['school']))[0]
    return None


HE_LEVELS = ('Bachelor', 'Master', 'Doctor', 'Graduate Certificate/Diploma (AU, AQF 8)', 'Graduate Diploma (NZ, Level 7)',
             'Postgraduate Certificate/Diploma (NZ & negara lain)')


def derive_price(r):
    """AP-07 (audit 04/12/2026): SATU catatan harga terstruktur untuk poster DAN caption. Mengembalikan None (fail closed)
    bila mata uang, nominal, periode atau kecocokan dengan estimasi per tahun tidak jelas.
    - Pendidikan tinggi (Bachelor/Master/Graduate) yang disimpan per term = biaya tahunan / 4 (estimasi TEG, bukan
      tagihan resmi) -> ditampilkan PER TAHUN (semua provider, bukan hanya nama 'University').
    - Trimester/semester harus cocok dengan biaya tahunan (x3 / x2, toleransi 15%)."""
    try:
        amount = float(r.get('tuition') or 0); annual = float(r.get('annual') or 0)
    except (TypeError, ValueError):
        return None
    cur = r.get('currency')
    exp = {'AU': 'AUD', 'NZ': 'NZD'}.get(r.get('country'))
    if not exp or cur not in (None, '', exp):
        return None
    cur = exp
    if amount <= 0 or annual <= 0:
        return None
    p0 = str(r.get('period') or '').split(' ')[0]
    per = PER.get(p0)
    if not per or per == 'unit':
        return None
    if r.get('programTotal'):
        tot = float(r['programTotal'])
        return {'currency': cur, 'amount': tot, 'period': 'program', 'annual': annual, 'total': tot,
                'hero': f"{cur} {money(tot)}", 'basis': 'biaya seluruh program'}
    if per == 'term':
        k = 4
        if r.get('level') in HE_LEVELS:
            if abs(annual - k * amount) > max(4, 0.01 * annual):
                return None  # angka per term bukan turunan biaya tahunan -> tidak jelas, tahan
            per, amount = 'tahun', annual
        elif abs(annual - k * amount) > 0.15 * annual and 'rata-rata' not in str(r.get('note') or ''):
            return None
    elif per in ('trimester', 'semester'):
        k = 3 if per == 'trimester' else 2
        if abs(annual - k * amount) > 0.15 * annual:
            return None
    elif per == 'tahun':
        if abs(annual - amount) > max(4, 0.01 * annual):
            return None
    elif per == 'program':
        return None  # kursus sekali bayar tanpa programTotal: tidak jelas
    return {'currency': cur, 'amount': amount, 'period': per, 'annual': annual, 'total': None,
            'hero': f"{cur} {money(amount)}", 'basis': 'per tahun (biaya resmi tahunan)' if per == 'tahun' else f'per {per}'}



CTA = 'Download app Talented: pricelist.talentededucationgroup.com'
CONFIDENTIAL = _re.compile(r'komisi|commission|master agent|bonus agen|incentive', _re.I)
from secret_terms import leaks as _leaks


def leaks(text):
    return bool(CONFIDENTIAL.search(text)) or _leaks(text)
VERIFIED_FILE = 'data/verified-prices.json'


def load_verified():
    import os
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), VERIFIED_FILE)
    try:
        return json.load(open(p, encoding='utf-8')).get('records', [])
    except (OSError, ValueError):
        return []


def _finite(x):
    import math
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def verified_for(r, today, records):
    """Catatan harga resmi yang cocok & masih berlaku, atau None. Semua syarat wajib (fail closed)."""
    for v in records or []:
        if v.get('provider') != r.get('school') or v.get('program') != r.get('program') or v.get('side') != r.get('side'):
            continue
        if r.get('city') not in (v.get('campuses') or []):
            continue
        if v.get('status') != 'verified' or v.get('price_type') != 'official':
            return None
        if not str(v.get('source_url') or '').startswith('https://') or len(str(v.get('source_ref') or '').strip()) < 10:
            return None
        host = urllib.parse.urlparse(v['source_url']).hostname or ''
        doms = v.get('official_domains') or []
        if not doms or not any(host == d or host.endswith('.' + d) for d in doms):
            return None  # sumber harus domain resmi provider yang tercatat di record
        try:
            va = datetime.date.fromisoformat(str(v.get('verified_at')))
        except ValueError:
            return None
        if va > today:
            return None
        if not isinstance(v.get('academic_year'), int) or not _finite(v.get('amount')) or not _finite(v.get('annual_amount')):
            return None
        if v.get('currency') != {'AU': 'AUD', 'NZ': 'NZD'}.get(r.get('country')):
            return None
        try:
            vf, vt = datetime.date.fromisoformat(v['valid_from']), datetime.date.fromisoformat(v['valid_to'])
        except (KeyError, TypeError, ValueError):
            return None
        if not (vf <= today <= vt):
            return None
        if v.get('billing_period') not in ('tahun', 'semester', 'trimester', 'term', 'program'):
            return None
        return v
    return None


def pricing_record(r, today=None, records=None):
    """AP-07 v2: harga yang dipromosikan HARUS dari catatan resmi terverifikasi (data/verified-prices.json).
    derive_price() (cek aritmetika pricelist) tetap jalan; bila pricelist tidak cocok dengan harga resmi -> tahan."""
    today = today or datetime.date.today()
    if any(not _finite(r.get(k)) for k in ('tuition', 'annual')):
        return None
    if 'greenwich' in str(r.get('school') or '').lower() and not verified_for(r, today, records if records is not None else load_verified()):
        return None  # jadwal bayar khusus (±6x/tahun): hanya dengan catatan resmi
    v = verified_for(r, today, records if records is not None else load_verified())
    if not v:
        return None  # tanpa bukti harga resmi = HOLD
    d = derive_price(r)
    if not d or abs(float(d['annual']) - float(v['annual_amount'])) > max(4, 0.01 * float(v['annual_amount'])):
        return None  # pricelist belum sama dengan harga resmi
    per = v['billing_period']
    return {'currency': v['currency'], 'amount': float(v['amount']), 'period': per, 'annual': float(v['annual_amount']), 'total': None,
            'year': v['academic_year'], 'hero': f"{v['currency']} {money(v['amount'])}", 'source': v['source_url'], 'verified_at': v['verified_at'],
            'price_type': 'official', 'basis': f"biaya kuliah internasional {v['academic_year']} (resmi)"}


def consistent(pr, cap, hero, per_line, r, footnote='', poster_text=''):
    """Poster (hero, baris periode, footnote) & caption: nominal, periode, tahun akademik, CTA baku sama; tanpa info rahasia."""
    if not pr or hero != pr['hero'] or hero not in cap:
        return False
    per = pr['period']
    if per != 'program':
        if f"per {per}" not in per_line or not _re.search(_re.escape(hero) + r'\s?/\s?' + per + r'\b', cap):
            return False
        if _re.search(_re.escape(hero) + r'\s?/\s?(?!' + per + r'\b)\w+', cap):
            return False
    if r.get('level') in HE_LEVELS and _re.search(r'/\s?term\b|per term', cap + ' ' + per_line, _re.I):
        return False
    if pr.get('year'):
        y = str(pr['year'])
        if y not in per_line or y not in cap:
            return False
        claimed = set(_re.findall(r'(?:biaya|tuition|fee)[^\n]{0,40}?\b(20\d\d)\b', cap + ' ' + per_line, _re.I))
        if claimed - {y}:
            return False  # tahun biaya lain yang bertentangan
    if CTA not in cap or CTA not in footnote:
        return False
    if leaks(cap + ' ' + per_line + ' ' + footnote + ' ' + poster_text):
        return False
    return True


def posts(now, closing, back_days=3):
    rows = load()
    recs = load_verified()
    enforce = _policy()[1]  # staging: slot memilih baris berharga resmi hanya di mode enforce (perilaku lama tetap)
    out = []
    # sekolah yang dipakai 14 hari terakhir (dihitung ulang secara deterministik)
    hist = {}
    # titik awal TETAP (bukan now-16 hari) supaya pilihan sekolah per hari tidak bergeser antar build
    # (24/11/2026: program:2026-11-23:b berubah dari CIHE ke CDU, poster lama tertimpa caption baru)
    start = datetime.date(2026, 11, 1)
    used = []
    for k in range(0, (now.date() - start).days + 1):
        day = start + datetime.timedelta(days=k)
        for slot, level, field, city in slots(day):
            ex = set(u for d0, u in used if (day - d0).days < 14)
            pool_f = (SHORTAGE if slot == 'b' else FIELDS)
            r = None
            for f2 in [field] + [x for x in pool_f[pool_f.index(field) + 1:] + pool_f[:pool_f.index(field)]]:
                r = pick(rows, level, f2, city, ex, ok=(lambda r_, d_=day: pricing_record(r_, d_, recs) is not None) if enforce else None)
                if r:
                    field = f2
                    break
            if not r:
                continue
            used.append((day, r['school']))
            hist[(day, slot)] = (level, field, r)
    for back in range(back_days):
        day = now.date() - datetime.timedelta(days=back)
        for slot, level, field, city in slots(day):
            if (day, slot) not in hist:
                continue
            level, field, r = hist[(day, slot)]
            pr = pricing_record(r, day, recs)
            if not pr:  # AP-07: harga tidak bisa dinyatakan dengan yakin -> postingan TIDAK dibuat (fail closed)
                continue
            per, r = pr['period'], dict(r, tuition=pr['amount'])
            lvl_id = {'Bachelor': 'S1', 'Master': 'S2', 'Certificate (NZ/negara lain)': 'Certificate',
                      'Graduate Diploma (NZ, Level 7)': 'Graduate Diploma', 'Graduate Certificate/Diploma (AU, AQF 8)': 'Graduate Diploma',
                      'Postgraduate Certificate/Diploma (NZ & negara lain)': 'Postgraduate Diploma'}.get(r['level'], r['level'])
            fid = FID.get(field, field)
            if r.get('subfield') == 'Health Management':  # QA 29/11/2026: bukan 'Kesehatan & Keperawatan'
                fid = 'Manajemen Kesehatan'
            if field == 'Community Services & Early Childhood':  # QA 27/11/2026: judul sesuai program
                pl_ = str(r['program']).lower()
                fid = 'Early Childhood' if 'early childhood' in pl_ else 'Community Services' if 'community' in pl_ else fid
            head = f"{lvl_id} {fid} di {r['city']}"
            cur = pr['currency']
            hero = pr['hero']
            yl = f" (biaya kuliah internasional {pr['year']})" if pr.get('year') else ''
            promo = ''  # audit 05/12: catatan promo pricelist tidak ditampilkan tanpa catatan promosi resmi terverifikasi
            sch = (r.get('scholarship') or {}).get('type')
            q = urllib.request.quote(r['school'])
            url = f"{SITE}/?lang=id&q={q}"
            lines = []
            if slot == 'n':
                lines.append(f"🇳🇿 {head} mulai {hero}/{per}{yl}! Kuliah di New Zealand: kampus aman & ramah, boleh kerja paruh waktu sesuai aturan visa pelajar. Info: {closing['lt']}")
            elif slot == 'b':
                lines.append(f"🇦🇺 Jurusan yang dibutuhkan di Australia: {fid}.\nMenurut Jobs and Skills Australia (Occupation Shortage List 2025), bidang kesehatan, pendidikan, konstruksi & trades termasuk yang masih kekurangan tenaga kerja.\n{head} mulai {hero}/{per}{yl}. Info: {closing['lt']}")
            else:
                lines.append(f"🔥 {head} mulai {hero}/{per}{yl}! Info: {closing['lt']}")
            det = [f"🏫 {r['school']}", f"📚 {r['program']}", f"⏱ {dur_id(r['duration'])} · " + (f"biaya seluruh program ± {cur} {money(r['programTotal'])}" if r.get('programTotal') else (f"biaya resmi {pr['year']}: {cur} {money(pr['annual'])}/tahun" if pr.get('year') else f"estimasi ± {cur} {money(r['annual'])}/tahun"))]
            if promo:
                det.append(f"🎁 {promo}")
            elif sch == 'Seleksi':
                det.append("🎓 Ada beasiswa kampus (seleksi)")
            if r.get('english'):
                eng = ' '.join(str(r['english']).split())
                if len(eng) > 110:  # QA 27/11/2026: jangan potong di tengah kata
                    eng = eng[:110].rsplit(' ', 1)[0].rstrip(' /(,;') + '…'
                det.append(f"🗣 Bahasa Inggris: {eng}")
            lines.append('\n'.join(det))
            lines.append(f"Cek dana awal, total biaya studi & saran rekening koran untuk visa di pricelist Talented (gratis): {url}\n\nBiaya lain (OSHC, visa, material) di app. Biaya final mengikuti offer letter resmi sekolah.")
            lines.append(CTA)  # AP-05: CTA baku
            lines.append("Scan QR di gambar atau klik link di bio untuk konsultasi gratis.")
            tags = '#KuliahDiNewZealand #StudyInNewZealand #TalentedEducation' if r['country'] == 'NZ' else '#KuliahDiAustralia #StudyInAustralia #TalentedEducation'
            cap = '\n\n'.join(lines) + '\n\n' + closing['text'] + '\n\n' + tags
            # QA 29/11/2026 (CHS 'AUD 7.800' tanpa periode): baris periode bayar SELALU baris info pertama (layout hanya
            # menggambar 2 baris info; dulu slot b menggeser baris periode ke posisi ke-3 sehingga hilang dari poster)
            per_line = (f"seluruh program · {dur_id(r['duration'])}" if r.get('programTotal')
                        else f"per {per} · biaya internasional {pr['year']}" if per != 'tahun' else f"per tahun · biaya internasional {pr['year']}")
            info = [per_line, f"{r['program']} · {dur_id(r['duration'])}", r['school']]  # AP-05: nama program di poster; nama sekolah jangan terpotong
            foot = ("Jurusan dibutuhkan di Australia (JSA 2025) · " if slot == 'b' else '') + CTA
            if not consistent(pr, cap, hero, per_line, r, foot, ' '.join([head] + info)):  # AP-07: poster & caption wajib dari catatan harga yang sama
                continue
            out.append({"id": f"program:{day.isoformat()}:{slot}", "kind": "promo", "date": day.isoformat(),
                        "title": {"id": head + ' mulai ' + hero + '/' + per}, "caption": cap, "country": r['country'], "provider": r['school'],
                        "spec": {"headline": head.upper(), "hero": hero, "info": info[:3],
                                 "footnote": foot,
                                 "topic": topic_for('Health Management' if r.get('subfield') == 'Health Management' else field, day, slot, r['country'])},
                        "url": url, "source": pr.get('source'), "price_record": {k: pr.get(k) for k in ('currency', 'amount', 'period', 'annual', 'year', 'source', 'verified_at', 'price_type')}})
    return out
