"""Kebijakan autopost mingguan (pemilik 10/12/2026). Jalankan: python3 tests/test_autopost_policy.py
Menguji scripts/autopost_policy.py (dipakai post_to_buffer.py) + filter whitelist di program_posts.py. Tanpa jaringan."""
import datetime, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
import autopost_policy as AP
import program_posts as P

WIB = AP.WIB
WL = {"items": [{"name": "University of Tasmania (UTAS)", "category": "HE"},
                {"name": "King's Own Institute (KOI) - Sydney", "category": "HE"},
                {"name": "CIHE Australia", "category": "HE"},
                {"name": "Greenwich Higher Education (Academy of Interactive Technology Pty Ltd)", "category": "HE"},
                {"name": "Greenwich College", "category": "college"},
                {"name": "Baxter Institute", "category": "college"}]}
POL = dict(AP.DEFAULT)
CTA = '\n\nDownload app Talented: pricelist.talentededucationgroup.com'
MON = datetime.date(2026, 12, 14)  # Senin minggu 2026-W51


def at(d, h):
    return datetime.datetime(d.year, d.month, d.day, h, 23, tzinfo=WIB)


def prog(n, school='University of Tasmania (UTAS)', cta=True):
    return {"guid": f"program:2026-12-1{n}:a", "text": f"🔥 S1 ...\n🏫 {school}\n📚 Bachelor" + (CTA if cta else '')}


def simulate(cands, days, runs=(8, 12, 16, 20), manual=(), meta=None, sent=None, social_posts=None):
    """putaran sederhana seperti post_to_buffer: tiap run, kandidat urut prioritas, dikirim ke 3 channel + story"""
    sent = sent if sent is not None else {}
    out, done = [], set()
    for d in days:
        for h in runs:
            now = at(d, h)
            res = AP.reserved_dates(set(manual), social_posts or {}, sent, now)
            for i in sorted(cands, key=lambda c: AP.sort_key(c, set(manual), WL, meta or {})):
                if i.get('date', '') > d.isoformat():
                    continue  # belum tayang (pubDate di masa depan)
                for kind_ch in ('feed|ig', 'feed|fb', 'feed|x', 'story|ig'):
                    if (i['guid'], kind_ch) in done:
                        continue  # sudah terkirim ke channel/format ini (buffer-sent 'sent')
                    ok, why = AP.gate(i, sent, now, POL, WL, set(manual), meta or {}, res)
                    if not ok:
                        break
                    AP.record(sent, i['guid'], now, manual=i['guid'] in manual)
                    done.add((i['guid'], kind_ch))
                    out.append((d.isoformat(), i['guid'], kind_ch))
    return sent, out


def contents(out):
    return sorted({(d, g) for d, g, _ in out})


TESTS = []
def t(f):
    TESTS.append(f); return f


@t
def week_cap_6_candidates_only_5():
    cands = [prog(n) for n in range(6)]
    sent, out = simulate(cands, [MON + datetime.timedelta(days=k) for k in range(7)])
    c = contents(out)
    days = [d for d, _ in c]
    assert len(c) == 5, c
    assert len(set(days)) == 5, 'maks 1 per hari'
    assert all(datetime.date.fromisoformat(d).weekday() in (0, 2, 4, 5, 6) for d in days), days
    assert AP.week_count(sent, MON) == 5
    assert len(out) == 5 * 4, 'satu konten ke 4 channel/format = 1 kuota'


@t
def max_one_per_day():
    pol = dict(POL, post_days=[0, 1, 2, 3, 4, 5, 6])
    sent = {}
    now = at(MON, 8)
    sent_n = 0
    for i in [prog(n) for n in range(6)]:
        ok, _ = AP.gate(i, sent, now, pol, WL, set(), {})
        if ok:
            AP.record(sent, i['guid'], now); sent_n += 1
    assert sent_n == 1, sent_n
    ok, why = AP.gate(prog(9), sent, at(MON, 20), pol, WL, set(), {})
    assert not ok and why == 'kuota-hari-penuh', why


@t
def week_boundary_monday_resets():
    sent = {}
    cands = [prog(n) for n in range(6)]
    simulate(cands, [MON + datetime.timedelta(days=k) for k in range(7)], sent=sent)
    nxt = MON + datetime.timedelta(days=7)
    ok, why = AP.gate({"guid": "program:2026-12-21:a", "text": "🏫 Baxter Institute" + CTA}, sent, at(nxt, 8), POL, WL, set(), {})
    assert ok, why


@t
def legacy_count_blocks_current_week():
    sent = {"weekly_legacy": {AP.week_key(MON): 9}}
    ok, why = AP.gate(prog(1), sent, at(MON, 8), POL, WL, set(), {})
    assert not ok and why == 'kuota-minggu-penuh', why


@t
def non_whitelist_rejected():
    for school in ('Torrens University Australia', 'TAFE NSW', 'Western Sydney University', 'ABM Further Education'):
        ok, why = AP.gate(prog(1, school), {}, at(MON, 8), POL, WL, set(), {})
        assert not ok and why == 'bukan-whitelist', (school, why)
    # promo: dari banner dengan nama sekolah varian (singkatan) tetap dikenali
    ok, why = AP.gate({"guid": "promo:koi-promo-2026", "text": "x" + CTA}, {}, at(MON, 8), POL, WL, set(), {"promo:koi-promo-2026": "King's Own Institute (KOI)"})
    assert ok, why
    ok, why = AP.gate({"guid": "promo:tafensw-partner-2026", "text": "x" + CTA}, {}, at(MON, 8), POL, WL, set(), {"promo:tafensw-partner-2026": "TAFE NSW"})
    assert not ok and why == 'bukan-whitelist', why


@t
def category_matching():
    assert AP.category_of("CIHE Australia (Crown Institute of Higher Education)", WL) == 'HE'
    assert AP.category_of("Greenwich College", WL) == 'college'
    assert AP.category_of("Greenwich Higher Education (Academy of Interactive Technology Pty Ltd)", WL) == 'HE'
    assert AP.category_of("University of Tasmania", WL) == 'HE'
    assert AP.category_of("Kent Institute Australia", WL) is None
    assert AP.category_of(None, WL) is None
    assert AP.category_of("UTAS", {"items": []}) is None  # tanpa whitelist = fail closed


@t
def non_lead_kinds_not_sent():
    for g in ('news:visa-fee-2027', 'scholarship:au-unsw|open', 'trust:2026-12-14', 'mix:2026-12-14:tips', 'site:2026-12-14:app',
              'video:proses-visa:2026-12-14', 'jobs:2026-12-14-1', 'post:2026-w51-umum'):
        meta = {g: 'Talented Education Group'}
        ok, why = AP.gate({"guid": g, "text": "🏫 University of Tasmania (UTAS)" + CTA if g.startswith('post:') else "teks" + CTA}, {}, at(MON, 8), POL, WL, set(), meta)
        assert not ok and why == 'bukan-lead', (g, why)
    # post: untuk sekolah whitelist = promo lead
    ok, why = AP.gate({"guid": "post:2026-w51-utas", "text": "x" + CTA}, {}, at(MON, 8), POL, WL, set(), {"post:2026-w51-utas": "University of Tasmania (UTAS)"})
    assert ok, why


@t
def lead_without_cta_rejected():
    ok, why = AP.gate(prog(1, cta=False), {}, at(MON, 8), POL, WL, set(), {})
    assert not ok and why == 'tanpa-cta', why


@t
def not_a_post_day():
    ok, why = AP.gate(prog(1), {}, at(MON + datetime.timedelta(days=1), 8), POL, WL, set(), {})  # Selasa
    assert not ok and why == 'bukan-hari-tayang', why


@t
def owner_manual_kept():
    g = 'post:2026-12-15-promo-pte'
    item = {"guid": g, "text": "Promo PTE (tanpa sekolah whitelist)"}
    sent = {"weekly_legacy": {AP.week_key(MON): 9}}  # minggu sudah penuh
    tue = MON + datetime.timedelta(days=1)  # Selasa bukan hari tayang autopost
    ok, why = AP.gate(item, sent, at(tue, 12), POL, WL, {g}, {})
    assert ok and why == 'manual-pemilik', why
    AP.record(sent, g, at(tue, 12), manual=True)
    assert AP.week_count(sent, tue) == 10, 'manual tetap dihitung di total minggu'
    ok, why = AP.gate(item, sent, at(tue, 16), POL, WL, {g}, {})
    assert ok and why == 'konten-sama', why  # channel/story berikutnya tidak menambah kuota
    ok, why = AP.gate({"guid": "post:2026-12-15-lain", "text": "x"}, sent, at(tue, 16), POL, WL, {"post:2026-12-15-lain"}, {})
    assert not ok and why == 'kuota-hari-penuh', why  # manual kedua di hari yang sama ditunda


@t
def manual_reserves_its_day_and_goes_first():
    g = 'post:2026-12-16-owner'
    sp = {"items": [{"id": "2026-12-16-owner", "date": "2026-12-16", "owner_manual": True}]}
    wed = MON + datetime.timedelta(days=2)
    cands = [prog(1), {"guid": g, "text": "Promo pemilik", "date": "2026-12-16"}]
    sent, out = simulate(cands, [MON, MON + datetime.timedelta(days=1), wed], manual={g}, social_posts=sp)
    c = contents(out)
    assert ('2026-12-14', 'program:2026-12-11:a') in c, c
    assert (wed.isoformat(), g) in c and len([1 for d, _ in c if d == wed.isoformat()]) == 1, c
    res = AP.reserved_dates({g}, sp, {}, at(MON, 8))
    assert res == {'2026-12-16'}, res
    ok, why = AP.gate(prog(5), {}, at(wed, 8), POL, WL, set(), {}, res)
    assert not ok and why == 'hari-dipesan-manual', why


@t
def he_before_college():
    meta = {}
    a = {"guid": "program:x:a", "text": "🏫 Baxter Institute" + CTA}
    b = {"guid": "program:x:b", "text": "🏫 CIHE Australia" + CTA}
    m = {"guid": "post:m", "text": "x"}
    order = sorted([a, b, m], key=lambda c: AP.sort_key(c, {"post:m"}, WL, meta))
    assert [o['guid'] for o in order] == ['post:m', 'program:x:b', 'program:x:a'], order


@t
def program_posts_whitelist_filter_and_priority():
    rows = [dict(school='Baxter Institute', program='Diploma A', level='Diploma', field='Business & Management', city='Sydney', annual=8000),
            dict(school='CIHE Australia', program='Diploma B', level='Diploma', field='Business & Management', city='Sydney', annual=12000),
            dict(school='Torrens University Australia', program='Diploma C', level='Diploma', field='Business & Management', city='Sydney', annual=5000)]
    f = P.whitelist_filter(rows, WL)
    assert [r['school'] for r in f] == ['Baxter Institute', 'CIHE Australia'], f
    r = P.pick(f, 'VET', 'Business & Management', 'Sydney', set())
    assert r['school'] == 'CIHE Australia', 'HE partner didahulukan walau college lebih murah'
    r = P.pick(f, 'VET', 'Business & Management', 'Sydney', set(), ok=lambda x: x['school'] != 'CIHE Australia')
    assert r['school'] == 'Baxter Institute'
    assert P.whitelist_filter(rows, {"items": []}) == []


@t
def public_whitelist_minimal():
    d = json.load(open(os.path.join(HERE, '..', 'data', 'autopost-whitelist.json'), encoding='utf-8'))
    assert d['items'], 'whitelist kosong'
    for it in d['items']:
        assert set(it) == {'name', 'category'}, it
        assert it['category'] in ('HE', 'college'), it
    txt = json.dumps(d).lower()
    for w in ('commission', 'komisi', 'student', 'siswa', 'agreement', 'master agent', '%'):
        assert w not in txt, w
    import secret_terms  # daftar istilah rahasia privat (secret TEG_CONFIDENTIAL_TERMS); tanpa daftar = dilewati di lokal
    if secret_terms.available():
        assert not secret_terms.leaks(json.dumps(d, ensure_ascii=False)), 'istilah rahasia di whitelist publik'


@t
def config_policy_on():
    c = json.load(open(os.path.join(HERE, '..', 'data', 'social-autopost.json'), encoding='utf-8'))
    p = c['weekly_policy']
    assert p['enabled'] and p['max_posts_per_week'] == 5 and p['max_posts_per_day'] == 1
    assert sorted(p['lead_prefixes']) == ['program:', 'promo:']
    sp = json.load(open(os.path.join(HERE, '..', 'data', 'social-posts.json'), encoding='utf-8'))
    assert 'post:2026-12-10-promo-pte-10' in AP.manual_guids(c, sp)


def run():
    ok = 0
    for f in TESTS:
        try:
            f(); ok += 1; print('PASS', f.__name__)
        except AssertionError as e:
            print('FAIL', f.__name__, '-', str(e)[:300])
    print(f'TOTAL {ok}/{len(TESTS)} PASS')
    return ok == len(TESTS)


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
