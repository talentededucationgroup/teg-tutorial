"""Kebijakan autopost (pemilik 10/12/2026 00:56 + revisi 01:05) - STAGING. Jalankan: python3 tests/test_autopost_policy.py
Menguji scripts/autopost_policy.py (dipakai post_to_buffer.py di mode enforce) + program_posts.py. Tanpa jaringan.
Whitelist di sini FIKTIF/uji (bukan data kerja sama sebenarnya; whitelist asli privat di teg-internal)."""
import datetime, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
import autopost_policy as AP
import program_posts as P

WIB = AP.WIB
WL = {"items": [
    {"name": "Example Institute of Higher Education (EIHE)", "category": "HE_DIRECT", "agreement_valid_to": "2027-12-31"},
    {"name": "Expired Institute of Higher Education", "category": "HE_DIRECT", "agreement_valid_to": "2026-11-30",
     "agreement_status": "expired-flag"},
    {"name": "Unknown Agreement University", "category": "HE_DIRECT", "agreement_valid_to": None},
    {"name": "Registration Problem College", "category": "COLLEGE_STUDENTS", "students": True, "provider_hold": "registrasi bermasalah"},
    {"name": "Pending Identity College (PIC)", "category": "COLLEGE_STUDENTS", "students": True, "identity_pending": True},
    {"name": "Sample College Sydney", "category": "COLLEGE_STUDENTS", "students": True},
    {"name": "Popular TAFE Verified", "category": "HIGH_DEMAND", "seed": True, "evidence": [], "application_route_verified": True},
    {"name": "Popular TAFE Unverified", "category": "HIGH_DEMAND", "seed": True, "evidence": [], "application_route_verified": False}],
      "program_holds": [{"code": "BSB80120", "reason": "registrasi CRICOS ditangguhkan/dibatalkan"}]}
POL = dict(AP.DEFAULT, enabled=True, mode='enforce')
CTA = '\n\n' + AP.CTA
MON = datetime.date(2026, 12, 14)  # Senin 2026-W51
APPROVED = {}


def at(d, h):
    return datetime.datetime(d.year, d.month, d.day, h, 23, tzinfo=WIB)


def prog(n, school='Example Institute of Higher Education (EIHE)', cta=True, **kw):
    it = {"guid": f"program:2026-12-{10 + n}:a", "text": f"S1 nomor {n} di kampus\n\U0001F3EB {school}\nBachelor" + (CTA if cta else ''),
          "link": f"https://pricelist.talentededucationgroup.com/?utm_campaign=promo&utm_content=p{n}",
          "program": f"Bachelor {n}", "topic": f"topik {n}"}
    it.update(kw)
    return it


def g(item, sent=None, now=None, manual=(), meta=None, reserved=(), approvals=None, pol=None):
    return AP.gate(item, sent if sent is not None else {}, now or at(MON, 8), pol or POL, WL, set(manual), meta or {}, reserved,
                   APPROVED if approvals is None else approvals)


def simulate(cands, days, runs=(8, 12, 16, 20), manual=(), sent=None, social_posts=None):
    sent = sent if sent is not None else {}
    out, done = [], set()
    for d in days:
        for h in runs:
            now = at(d, h)
            res = AP.reserved_dates(set(manual), social_posts or {}, sent, now)
            for i in sorted(cands, key=lambda c: AP.sort_key(c, set(manual), WL, {}, sent, now, POL)):
                if i.get('date', '') > d.isoformat():
                    continue
                for kind_ch in ('feed|ig', 'feed|fb', 'feed|x', 'story|ig'):
                    if (i['guid'], kind_ch) in done:
                        continue
                    ok, why = AP.gate(i, sent, now, POL, WL, set(manual), {}, res, APPROVED)
                    if not ok:
                        break
                    AP.record(sent, i, now, manual=i['guid'] in manual, cat=AP.content_category(i, POL, WL, d, {}))
                    done.add((i['guid'], kind_ch))
                    out.append((d.isoformat(), i['guid'], kind_ch))
    return sent, out


def contents(out):
    return sorted({(d, gd) for d, gd, _ in out})


TESTS = []
def t(f):
    TESTS.append(f); return f


@t
def week_cap_6_candidates_only_5():
    # 6 kandidat dari 6 provider eligible berbeda (fiktif)
    wl6 = {"items": [{"name": f"Kampus Uji {k}", "category": "COLLEGE_STUDENTS", "students": True} for k in range(6)]}
    sent, out, done = {}, [], set()
    cands = [prog(k, school=f'Kampus Uji {k}') for k in range(6)]
    for d in [MON + datetime.timedelta(days=k) for k in range(7)]:
        for h in (8, 12, 16, 20):
            now = at(d, h)
            for i in cands:
                for ch in ('ig', 'fb', 'x', 'story'):
                    if (i['guid'], ch) in done:
                        continue
                    ok, _ = AP.gate(i, sent, now, POL, wl6, set(), {}, (), {})
                    if not ok:
                        break
                    AP.record(sent, i, now); done.add((i['guid'], ch)); out.append((d.isoformat(), i['guid'], ch))
    c = contents(out)
    assert len(c) == 5, c
    assert len({d for d, _ in c}) == 5, 'maks 1 per hari'
    assert all(datetime.date.fromisoformat(d).weekday() in (0, 2, 4, 5, 6) for d, _ in c)
    assert len(out) == 5 * 4, 'satu konten di 4 channel/format = 1 kuota'


@t
def max_one_per_day():
    pol = dict(POL, post_days=list(range(7)))
    wl6 = {"items": [{"name": f"Kampus Uji {k}", "category": "COLLEGE_STUDENTS", "students": True} for k in range(6)]}
    sent = {}
    n = 0
    for k in range(6):
        i = prog(k, school=f'Kampus Uji {k}')
        ok, _ = AP.gate(i, sent, at(MON, 8), pol, wl6, set(), {}, (), {})
        if ok:
            AP.record(sent, i, at(MON, 8)); n += 1
    assert n == 1, n


@t
def legacy_count_blocks_week():
    ok, why = g(prog(1), sent={"weekly_legacy": {AP.week_key(MON): 9}})
    assert not ok and why == 'kuota-minggu-penuh', why


@t
def categories_eligibility():
    today = MON
    assert AP.eligible_category('Example Institute of Higher Education (EIHE)', WL, today) == 'HE_DIRECT'
    assert AP.eligible_category('EIHE', WL, today) == 'HE_DIRECT'
    assert AP.eligible_category('Expired Institute of Higher Education', WL, today) == 'HE_DIRECT', 'agreement lewat != partner putus'
    assert AP.eligible_category('Unknown Agreement University', WL, today) == 'HE_DIRECT', 'agreement belum tercatat tetap partner'
    assert AP.eligible_category('Registration Problem College', WL, today) is None, 'provider_hold menahan'
    assert AP.eligible_category('Pending Identity College (PIC)', WL, today) is None, 'identity_pending keluar sementara'
    assert AP.eligible_category('Sample College Sydney', WL, today) == 'COLLEGE_STUDENTS'
    assert AP.eligible_category('Popular TAFE Verified', WL, today) == 'HIGH_DEMAND'
    assert AP.eligible_category('Popular TAFE Unverified', WL, today) is None, 'application_route_verified=false'
    assert AP.eligible_category('Kampus Lain', WL, today) is None
    assert AP.eligible_category('EIHE', {"items": []}, today) is None, 'tanpa whitelist = fail closed'


@t
def non_whitelist_rejected():
    for s in ('Kampus Lain', 'Popular TAFE Unverified', 'Registration Problem College', 'PIC'):
        ok, why = g(prog(1, school=s))
        assert not ok and why == 'bukan-whitelist', (s, why)


@t
def expired_agreement_keeps_partner_status_and_eligibility():
    """aturan pemilik 01:13: agreement kedaluwarsa -> status partner, kategori & kelayakan TETAP"""
    import copy
    wl_active = copy.deepcopy(WL)
    wl_exp = copy.deepcopy(WL)
    for it in wl_active['items'] + wl_exp['items']:
        if it['name'].startswith('Example Institute'):
            it['agreement_valid_to'] = '2027-12-31'
    for it in wl_exp['items']:
        if it['name'].startswith('Example Institute'):
            it['agreement_valid_to'] = '2026-01-31'; it["agreement_status"] = "expired-flag"
    for d in (MON, MON + datetime.timedelta(days=400)):
        a = AP.eligible_category('EIHE', wl_active, d)
        b = AP.eligible_category('EIHE', wl_exp, d)
        assert a == b == 'HE_DIRECT', (d, a, b)
    ra = AP.gate(prog(1), {}, at(MON, 8), POL, wl_active, set(), {}, (), {})
    rb = AP.gate(prog(1), {}, at(MON, 8), POL, wl_exp, set(), {}, (), {})
    assert ra == rb and ra[0], (ra, rb)
    assert 'agreement' not in json.dumps(AP.content_issues(prog(1), 'HE_DIRECT', POL))


@t
def no_auto_move_he_direct_to_high_demand():
    for d in (MON, MON + datetime.timedelta(days=800)):
        for n in ('EIHE', 'Expired Institute of Higher Education', 'Unknown Agreement University'):
            assert AP.eligible_category(n, WL, d) == 'HE_DIRECT', (n, d)
    import inspect
    src = inspect.getsource(AP)
    assert "'HIGH_DEMAND'" not in inspect.getsource(AP.eligible_category).split("if c == 'HIGH_DEMAND'")[0], 'tidak ada pemetaan ke HIGH_DEMAND'
    assert 'category\'] = \'HIGH_DEMAND' not in src and "['category'] = 'HIGH_DEMAND'" not in src


@t
def program_suspension_holds_only_that_program():
    held = prog(1, program='Graduate Diploma of Management (Learning) BSB80120')
    ok, why = g(held)
    assert not ok and why == 'program-ditahan:BSB80120', why
    other = prog(2, program='Diploma of Leadership and Management BSB50420')
    ok, why = g(other)
    assert ok, ('program lain provider yang sama tetap boleh', why)
    assert AP.eligible_category('EIHE', WL, MON) == 'HE_DIRECT', 'status partner tidak dihapus'


@t
def non_lead_kinds_not_sent():
    for gd in ('news:x', 'scholarship:x|open', 'trust:2026-12-14', 'mix:2026-12-14:tips', 'site:2026-12-14:app',
               'video:proses-visa:2026-12-14', 'jobs:2026-12-14-1', 'post:umum'):
        ok, why = g({"guid": gd, "text": "teks" + CTA, "link": "https://x/?utm_campaign=a&utm_content=" + gd}, meta={gd: 'Talented Education Group'})
        assert not ok and why == 'bukan-lead', (gd, why)


@t
def official_partner_phrase_rejected_for_non_he_direct():
    for s, cat in (('Sample College Sydney', 'COLLEGE_STUDENTS'), ('Popular TAFE Verified', 'HIGH_DEMAND')):
        for phrase in ('Talented official partner kampus ini', 'TEG mitra resmi kampus ini', 'partner resmi'):
            it = prog(1, school=s); it['text'] = phrase + '\n' + it['text']
            ok, why = g(it, approvals={it['guid']: {}})
            assert not ok and why == 'isi:klaim-partner-resmi', (s, phrase, why)
    it = prog(1); it['text'] = 'Talented mitra resmi kampus ini\n' + it['text']
    assert AP.content_issues(it, 'HE_DIRECT', POL) == [], 'HE_DIRECT boleh (agreement aktif)'


@t
def promises_rejected():
    for phrase, code in (('Visa pasti granted!', 'janji-visa'), ('dijamin visa', 'janji-visa'), ('pasti dapat kerja', 'janji-kerja'),
                         ('dijamin PR', 'janji-pr'), ('pasti dapat beasiswa', 'janji-beasiswa'), ('guaranteed job', 'janji-kerja')):
        it = prog(1); it['text'] = phrase + '\n' + it['text']
        ok, why = g(it)
        assert not ok and why == 'isi:' + code, (phrase, why)


@t
def testimonial_and_ai_image_rejected():
    ok, why = g(prog(1, testimonial=True))
    assert not ok and why == 'isi:testimoni-tidak-terverifikasi', why
    ok, why = g(prog(1, ai_image_realistic=True))
    assert not ok and why == 'isi:gambar-ai-seolah-nyata', why
    ok, why = g(prog(1, testimonial=True, testimonial_verified=True))
    assert ok, why


@t
def cta_and_carousel():
    ok, why = g(prog(1, cta=False))
    assert not ok and why == 'isi:tanpa-cta-baku', why
    ok, why = g(prog(1, slides=['slide 1 ' + AP.CTA, 'slide 2 tanpa cta']))
    assert not ok and why == 'isi:cta-bukan-di-slide-terakhir', why
    ok, why = g(prog(1, slides=['slide 1', 'slide 2\n' + AP.CTA]))
    assert ok, why


@t
def unique_campaign_and_duplicates():
    sent = {}
    a = prog(1)
    AP.record(sent, a, at(MON, 8))
    b = prog(2, link=a['link'])
    ok, why = g(b, sent=sent, now=at(MON + datetime.timedelta(days=2), 8))
    assert not ok and why == 'utm-campaign-dipakai', why
    c = prog(3, school='Sample College Sydney'); c['text'] = a['text']
    ok, why = g(c, sent=sent, now=at(MON + datetime.timedelta(days=2), 8))
    assert not ok and why == 'caption-identik', why
    sent2 = {}
    AP.record(sent2, prog(1, image_hash='abc'), at(MON, 8))
    ok, why = g(prog(4, school='Sample College Sydney', image_hash='abc'), sent=sent2, now=at(MON + datetime.timedelta(days=60), 8))
    assert not ok and why == 'poster-identik', why
    ok, why = g(prog(5, link='https://pricelist.talentededucationgroup.com/'))
    assert not ok and why == 'isi:tanpa-utm-campaign', why


@t
def repeat_28_days_and_high_demand_exception():
    sent = {}
    AP.record(sent, prog(1), at(MON, 8))
    ok, why = g(prog(2), sent=sent, now=at(MON + datetime.timedelta(days=16), 8))  # sekolah sama 16 hari kemudian
    assert not ok and why == 'ulang-28-hari', why
    ok, why = g(prog(2), sent=sent, now=at(MON + datetime.timedelta(days=30), 8))
    assert ok, why
    s2 = {}
    hd = 'Popular TAFE Verified'
    AP.record(s2, prog(1, school=hd, angle='biaya'), at(MON, 8), meta={})
    ok, why = g(prog(2, school=hd, angle='intake'), sent=s2, now=at(MON + datetime.timedelta(days=2), 8), approvals={'program:2026-12-12:a': {}})
    assert ok, ('HIGH_DEMAND beda program & sudut boleh', why)
    ok, why = g(prog(2, school=hd, angle='biaya'), sent=s2, now=at(MON + datetime.timedelta(days=2), 8), approvals={'program:2026-12-12:a': {}})
    assert not ok and why == 'ulang-28-hari', why


@t
def manager_approval_for_promo_and_risky():
    it = prog(1, guid='promo:eihe-2027')
    it['link'] = 'https://x/?utm_campaign=promo&utm_content=eihe'
    ok, why = g(it)
    assert not ok and why == 'butuh-persetujuan-manajer', why
    ok, why = g(it, approvals={'promo:eihe-2027': {"by": "manajer", "at": "2026-12-13"}})
    assert ok, why
    ok, why = g(prog(1, school='Popular TAFE Verified'))
    assert not ok and why == 'butuh-persetujuan-manajer', 'HIGH_DEMAND = berisiko'
    risky = prog(1); risky['text'] = 'Ada diskon 10%!\n' + risky['text']
    ok, why = g(risky)
    assert not ok and why == 'butuh-persetujuan-manajer', why


@t
def doubtful_held():
    ok, why = g(prog(1, needs_check=True))
    assert not ok and why == 'isi:meragukan-ditahan', why


@t
def owner_manual_kept():
    gd = 'post:2026-12-15-owner'
    item = {"guid": gd, "text": "Info dari pemilik" + CTA, "link": "https://x/?utm_campaign=marketing&utm_content=owner"}
    sent = {"weekly_legacy": {AP.week_key(MON): 9}}
    tue = MON + datetime.timedelta(days=1)
    ok, why = g(item, sent=sent, now=at(tue, 12), manual={gd})
    assert ok and why == 'manual-pemilik', why
    AP.record(sent, item, at(tue, 12), manual=True)
    ok, why = g(item, sent=sent, now=at(tue, 16), manual={gd})
    assert ok and why == 'konten-sama', why
    other = {"guid": "post:lain", "text": "lain" + CTA, "link": "https://x/?utm_campaign=m&utm_content=lain"}
    ok, why = g(other, sent=sent, now=at(tue, 16), manual={'post:lain'})
    assert not ok and why == 'kuota-hari-penuh', why
    bad = {"guid": "post:janji", "text": "Visa pasti granted" + CTA, "link": "https://x/?utm_campaign=m&utm_content=j"}
    ok, why = g(bad, now=at(MON + datetime.timedelta(days=3), 8), manual={'post:janji'})
    assert not ok and why == 'isi:janji-visa', 'manual tetap lewat cek isi'


@t
def manual_reserves_day():
    gd = 'post:2026-12-16-owner'
    sp = {"items": [{"id": "2026-12-16-owner", "date": "2026-12-16", "owner_manual": True}]}
    res = AP.reserved_dates({gd}, sp, {}, at(MON, 8))
    assert res == {'2026-12-16'}, res
    ok, why = g(prog(1), now=at(MON + datetime.timedelta(days=2), 8), reserved=res)
    assert not ok and why == 'hari-dipesan-manual', why


@t
def monthly_mix_priority():
    sent = {}
    for k in range(3):
        AP.record(sent, {"guid": f"x{k}", "text": f"t{k}"}, at(MON - datetime.timedelta(days=k + 1), 8), cat='HE_DIRECT')
    he, col = prog(1), prog(2, school='Sample College Sydney')
    a = AP.sort_key(he, set(), WL, {}, sent, at(MON, 8), POL)
    b = AP.sort_key(col, set(), WL, {}, sent, at(MON, 8), POL)
    assert b < a, ('HE_DIRECT sudah melebihi target bulan ini -> college didahulukan', a, b)
    assert AP.sort_key({"guid": "post:m"}, {"post:m"}, WL, {}) == (0, 0, 0)


@t
def program_posts_filter_and_priority():
    rows = [dict(school='Sample College Sydney', program='Diploma A', level='Diploma', field='Business & Management', city='Sydney', annual=8000),
            dict(school='Example Institute of Higher Education (EIHE)', program='Diploma B', level='Diploma', field='Business & Management', city='Sydney', annual=12000),
            dict(school='Popular TAFE Unverified', program='Diploma C', level='Diploma', field='Business & Management', city='Sydney', annual=5000)]
    f = P.whitelist_filter(rows, WL, MON)
    assert [r['school'] for r in f] == ['Sample College Sydney', 'Example Institute of Higher Education (EIHE)'], f
    r = P.pick(f, 'VET', 'Business & Management', 'Sydney', set())
    assert r['school'] == 'Example Institute of Higher Education (EIHE)', 'HE_DIRECT didahulukan'
    assert P.whitelist_filter(rows, {"items": []}, MON) == []


@t
def staging_not_enforced_in_production_config():
    c = json.load(open(os.path.join(HERE, '..', 'data', 'social-autopost.json'), encoding='utf-8'))
    assert not AP.policy_enforced(c), 'kebijakan baru TIDAK boleh aktif sebelum audit AQ-040 + persetujuan pemilik'
    assert c['weekly_policy']['mode'] == 'staging' and c['weekly_policy']['enabled'] is False
    assert c.get('emergency_pause') is True, 'pemilik 16/12/2026 22:14: autopost production di-pause sampai AQ-040 PASS independen'
    assert AP.policy_enforced({"weekly_policy": {"enabled": True, "mode": "enforce"}})
    assert not AP.policy_enforced({"weekly_policy": {"enabled": True, "mode": "staging"}})


@t
def no_public_whitelist():
    root = os.path.join(HERE, '..')
    assert not os.path.exists(os.path.join(root, 'data', 'autopost-whitelist.json')), 'whitelist berkategori dilarang di repo publik'
    for dp, dn, fn in os.walk(os.path.join(root, 'data')):
        for f in fn:
            if f.endswith('.json') and f != 'social-autopost.json':
                txt = open(os.path.join(dp, f), encoding='utf-8', errors='ignore').read()
                assert 'HE_DIRECT' not in txt and 'COLLEGE_STUDENTS' not in txt, f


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
