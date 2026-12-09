"""Kebijakan autopost (pemilik 10/12/2026 00:56 WIB + revisi 01:05 WIB) - STAGING, belum aktif di production.

Aktif hanya bila data/social-autopost.json weekly_policy.enabled == true DAN mode == "enforce".
Sampai itu post_to_buffer.py & program_posts.py berperilaku seperti sebelum 10/12/2026 (kecuali emergency_pause).

Aturan:
- Kategori provider (whitelist PRIVAT, tidak ada salinan publik): HE_DIRECT (HE dengan riwayat kerja sama
  direct/indirect; status agreement TIDAK memengaruhi kelayakan - aturan pemilik 01:13), COLLEGE_STUDENTS (college yang
  sudah ada siswa TEG), HIGH_DEMAND (provider populer; hanya bila application_route_verified == true). Penahan hanya:
  provider_hold, identity_pending, program_holds (per program, mis. BSB80120). Kategori konten COMPARISON (perbandingan/pathway/pengalaman siswa nyata).
  Whitelist dibaca dari secret TEG_AUTOPOST_WHITELIST (JSON) atau TEG_AUTOPOST_WHITELIST_FILE; tanpa itu = fail closed.
- Maks. 5 konten/minggu (Senin-Minggu WIB), maks. 1/hari; 1 konten di banyak channel/format = 1 (Story/Reel ikut).
  Boleh kurang dari target bila materi tidak lolos.
- Komposisi bulanan target (fleksibel): HE_DIRECT 40%, COLLEGE_STUDENTS 25%, HIGH_DEMAND 25%, COMPARISON 10% -
  hanya untuk urutan prioritas (kategori yang paling kurang dari target didahulukan), bukan kuota keras.
- Pengulangan: sekolah/program/topik yang sama tidak boleh dalam 28 hari; HIGH_DEMAND boleh bila program DAN sudut
  (angle) berbeda. Caption/poster identik (hash) selalu dilarang.
- Isi: CTA baku wajib (carousel: di slide terakhir), utm_campaign unik per konten, tanpa "official partner"/"mitra resmi"
  untuk non-HE_DIRECT, tanpa janji visa/kerja/PR/beasiswa, tanpa testimoni karangan / gambar AI realistis.
- Promo baru & konten berisiko tinggi wajib persetujuan manajer (data/social-approvals.json).
- Item manual pemilik (owner_manual) bebas kuota mingguan & hari tayang, tetap maks. 1/hari, tetap lewat semua cek isi.
Fungsi murni (tanpa jaringan): tests/test_autopost_policy.py."""
import datetime, hashlib, json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIB = datetime.timezone(datetime.timedelta(hours=7))
CTA = 'Download app Talented: pricelist.talentededucationgroup.com'
PROVIDER_CATS = ('HE_DIRECT', 'COLLEGE_STUDENTS', 'HIGH_DEMAND')
DEFAULT = {"enabled": False, "mode": "staging", "max_posts_per_week": 5, "max_posts_per_day": 1, "post_days": [0, 2, 4, 5, 6],
           "lead_prefixes": ["program:", "promo:"], "comparison_prefixes": ["compare:", "pathway:"],
           "post_prefix_whitelisted": True, "repeat_days": 28,
           "monthly_mix": {"HE_DIRECT": 0.40, "COLLEGE_STUDENTS": 0.25, "HIGH_DEMAND": 0.25, "COMPARISON": 0.10},
           "approval_required_prefixes": ["promo:"], "approval_required_categories": ["HIGH_DEMAND", "COMPARISON"]}

PARTNER_CLAIM = re.compile(r'official\s+partner|mitra\s+resmi|partner\s+resmi|resmi\s+bermitra|authori[sz]ed\s+partner', re.I)
PROMISES = [
    ('janji-visa', re.compile(r'visa\s+(pasti|dijamin|granted|100\s?%)|(pasti|dijamin|jaminan)\s+(dapat\s+)?visa|guaranteed\s+visa|visa\s+guarantee', re.I)),
    ('janji-kerja', re.compile(r'(pasti|dijamin|jaminan)\s+(dapat\s+)?(kerja|pekerjaan)|guaranteed\s+(job|employment)|job\s+guarantee', re.I)),
    ('janji-pr', re.compile(r'(pasti|dijamin|jaminan)\s+(dapat\s+)?(pr\b|permanent\s+residen)|guaranteed\s+pr\b|jalur\s+pasti\s+pr', re.I)),
    ('janji-beasiswa', re.compile(r'(pasti|dijamin|jaminan)\s+(dapat\s+)?(beasiswa|scholarship)|guaranteed\s+scholarship', re.I)),
]
RISKY = re.compile(r'\bpromo\b|diskon|discount|potongan|beasiswa|scholarship|cashback|gratis\s+biaya', re.I)


def _n(s):
    return ''.join(re.findall(r'[a-z0-9]+', str(s or '').lower().replace('’', "'").replace("'", '')))


def name_keys(name):
    """kunci pencocokan nama sekolah: nama penuh, nama tanpa (...) & tanpa ' - Kota', isi (...) (singkatan/nama panjang)"""
    s = str(name or '')
    base = re.sub(r'\([^)]*\)', ' ', s)
    base = re.sub(r'\s[-–]\s.*$', '', base)
    keys = {_n(s), _n(base)} | {_n(p) for p in re.findall(r'\(([^)]*)\)', s)}
    return {k for k in keys if len(k) >= 3}


def load_whitelist():
    """PRIVAT: dari secret (env) saja - tidak ada salinan publik di repo. Tanpa secret = kosong (fail closed)."""
    raw = os.environ.get('TEG_AUTOPOST_WHITELIST') or ''
    f = os.environ.get('TEG_AUTOPOST_WHITELIST_FILE')
    try:
        if not raw and f:
            raw = open(f, encoding='utf-8').read()
        d = json.loads(raw) if raw else {}
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d.get('items'), list) else {"items": []}


def entry_of(provider, wl):
    pk = name_keys(provider)
    if not pk:
        return None
    for it in wl.get('items', []):
        if pk & name_keys(it.get('name')):
            return it
    return None


def eligible_category(provider, wl, today):
    """kategori provider yang BOLEH diposting hari ini, atau None (fail closed).
    Aturan pemilik 10/12/2026 01:13: status partnership TERPISAH dari status agreement. Agreement kedaluwarsa
    ("Agreement Expired - Renewal Pending") TIDAK mengubah kategori/kelayakan; field agreement_* tidak dibaca di sini.
    Yang menahan provider hanya: provider_hold (masalah registrasi / larangan menerima siswa) dan identity_pending.
    Kategori tidak pernah dipindah otomatis (HE_DIRECT tidak jadi HIGH_DEMAND)."""
    it = entry_of(provider, wl)
    if not it:
        return None
    if it.get('identity_pending') or it.get('provider_hold'):
        return None
    c = it.get('category')
    if c == 'HE_DIRECT':
        return c
    if c == 'COLLEGE_STUDENTS':
        return c if it.get('students') is True else None
    if c == 'HIGH_DEMAND':
        return c if it.get('application_route_verified') is True else None
    return None


def category_of(provider, wl, today=None):
    return eligible_category(provider, wl, today or datetime.date.today())


def wib_date(now):
    return now.astimezone(WIB).date()


def week_key(d):
    y, w, _ = d.isocalendar()
    return '%d-W%02d' % (y, w)


def _log(sent):
    return sent.setdefault('weekly_posts', {})


def entries(sent):
    return [e for v in _log(sent).values() for e in v]


def counted(sent, guid):
    return any(e.get('guid') == guid for e in entries(sent))


def week_count(sent, d):
    wk = week_key(d)
    return len(_log(sent).get(wk, [])) + int((sent.get('weekly_legacy') or {}).get(wk, 0))


def day_count(sent, d):
    return sum(1 for e in _log(sent).get(week_key(d), []) if e.get('date') == d.isoformat())


def manual_guids(cfg, social_posts=None):
    g = set(cfg.get('owner_manual_guids') or [])
    for p in (social_posts or {}).get('items', []):
        if p.get('owner_manual') and p.get('id'):
            g.add('post:' + p['id'])
    return g


def reserved_dates(manual, social_posts, sent, now, max_age_days=4):
    """tanggal yang dipesan item manual pemilik yang belum tayang (autopost tidak mengambil hari itu)"""
    today = wib_date(now)
    out = set()
    for p in (social_posts or {}).get('items', []):
        g = 'post:' + str(p.get('id'))
        if g not in manual or counted(sent, g):
            continue
        try:
            pd = datetime.date.fromisoformat(str(p.get('date')))
        except ValueError:
            continue
        if pd >= today:
            out.add(pd.isoformat())
        elif (today - pd).days <= max_age_days:
            out.add(today.isoformat())
    return out


def provider_of(item, meta):
    p = (meta or {}).get(item.get('guid'))
    if p:
        return p
    m = re.search(r'^\U0001F3EB\s*(.+)$', item.get('text') or '', re.M)
    return m.group(1).strip() if m else None


def text_hash(t):
    return hashlib.sha256(' '.join(str(t or '').lower().split()).encode()).hexdigest()[:20]


def utm_campaign(link):
    """campaign ID unik per konten = utm_campaign (+ '/' + utm_content bila ada). build_updates.py saat ini memakai
    utm_campaign=<jenis> saja -> sebelum mode enforce, link wajib diberi utm_content=<guid> (lihat AQ-040)."""
    q = str(link or '')
    m = re.search(r'[?&]utm_campaign=([^&#\s]+)', q)
    if not m:
        return None
    c = re.search(r'[?&]utm_content=([^&#\s]+)', q)
    return m.group(1) + ('/' + c.group(1) if c else '')


def content_category(item, pol, wl, today, meta):
    guid = item.get('guid') or ''
    if any(guid.startswith(p) for p in pol['comparison_prefixes']) or item.get('content_category') == 'COMPARISON':
        return 'COMPARISON'
    return eligible_category(provider_of(item, meta), wl, today)


def program_held(item, wl):
    """program ditangguhkan/dibatalkan (mis. BSB80120): hanya konten yang memuat program itu yang ditahan"""
    t = ' '.join(str(item.get(k) or '') for k in ('text', 'program', 'title')) + ' ' + ' '.join(map(str, item.get('slides') or []))
    for h in (wl or {}).get('program_holds', []):
        code = str(h.get('code') if isinstance(h, dict) else h)
        if code and re.search(r'(?<![A-Za-z0-9])' + re.escape(code) + r'(?![A-Za-z0-9])', t, re.I):
            return code
    return None


def content_issues(item, cat, pol):
    """masalah isi (list kode). Kosong = lolos."""
    t = item.get('text') or ''
    slides = item.get('slides')
    out = []
    if slides:
        if CTA not in str(slides[-1]):
            out.append('cta-bukan-di-slide-terakhir')
    elif CTA not in t:
        out.append('tanpa-cta-baku')
    alltext = t + ' ' + ' '.join(map(str, slides or [])) + ' ' + str(item.get('title') or '')
    if cat != 'HE_DIRECT' and PARTNER_CLAIM.search(alltext):
        out.append('klaim-partner-resmi')
    out += [k for k, rx in PROMISES if rx.search(alltext)]
    if item.get('testimonial') and not item.get('testimonial_verified'):
        out.append('testimoni-tidak-terverifikasi')
    if item.get('ai_image_realistic'):
        out.append('gambar-ai-seolah-nyata')
    if not utm_campaign(item.get('link')):
        out.append('tanpa-utm-campaign')
    if item.get('needs_check'):
        out.append('meragukan-ditahan')  # jalur aplikasi/harga/intake/masa promo belum pasti
    return out


def repeat_issue(item, sent, now, pol, cat, meta):
    """duplikat & pengulangan 28 hari"""
    log = entries(sent)
    th, ih = text_hash(item.get('text')), item.get('image_hash')
    if any(e.get('text_hash') == th for e in log):
        return 'caption-identik'
    if ih and any(e.get('image_hash') == ih for e in log):
        return 'poster-identik'
    camp = utm_campaign(item.get('link'))
    if camp and any(e.get('utm_campaign') == camp for e in log):
        return 'utm-campaign-dipakai'
    d = wib_date(now)
    lim = (d - datetime.timedelta(days=int(pol['repeat_days']))).isoformat()
    recent = [e for e in log if e.get('date', '') > lim]
    school = _n(provider_of(item, meta))
    prog, topic, angle = _n(item.get('program')), _n(item.get('topic')), _n(item.get('angle'))
    for e in recent:
        same_school = school and e.get('school') == school
        if cat == 'HIGH_DEMAND' and same_school:
            if prog and angle and e.get('program') != prog and e.get('angle') != angle:
                continue  # pengecualian HIGH_DEMAND: program & sudut berbeda signifikan
            return 'ulang-28-hari'
        if same_school or (prog and e.get('program') == prog) or (topic and e.get('topic') == topic):
            return 'ulang-28-hari'
    return None


def gate(item, sent, now, pol, wl, manual, meta, reserved=(), approvals=None):
    """(boleh, alasan). Tidak mengubah state."""
    pol = dict(DEFAULT, **(pol or {}))
    guid = item.get('guid') or ''
    if counted(sent, guid):
        return True, 'konten-sama'  # channel/format lain dari konten yang sudah dihitung
    d = wib_date(now)
    is_manual = guid in manual
    cat = content_category(item, pol, wl, d, meta)
    if not is_manual:
        is_lead = any(guid.startswith(p) for p in pol['lead_prefixes']) or cat == 'COMPARISON' or (
            pol.get('post_prefix_whitelisted') and guid.startswith('post:') and cat)
        if not is_lead:
            return False, 'bukan-lead'
        if not cat:
            return False, 'bukan-whitelist'
    held = program_held(item, wl)
    if held:
        return False, 'program-ditahan:' + held
    issues = content_issues(item, cat, pol)
    if issues:
        return False, 'isi:' + issues[0]
    rep = repeat_issue(item, sent, now, pol, cat, meta)
    if rep:
        return False, rep
    if not is_manual:
        risky = any(guid.startswith(p) for p in pol['approval_required_prefixes']) or cat in pol['approval_required_categories'] \
            or bool(RISKY.search(item.get('text') or ''))
        if risky and guid not in (approvals or {}):
            return False, 'butuh-persetujuan-manajer'
        if d.weekday() not in pol['post_days']:
            return False, 'bukan-hari-tayang'
        if week_count(sent, d) >= int(pol['max_posts_per_week']):
            return False, 'kuota-minggu-penuh'
        if d.isoformat() in set(reserved or ()):
            return False, 'hari-dipesan-manual'
    if day_count(sent, d) >= int(pol['max_posts_per_day']):
        return False, 'kuota-hari-penuh'
    return True, 'manual-pemilik' if is_manual else 'lead:' + cat


def record(sent, item, now, manual=False, cat=None, meta=None):
    guid = item.get('guid') if isinstance(item, dict) else item
    if counted(sent, guid):
        return
    d = wib_date(now)
    e = {"guid": guid, "date": d.isoformat()}
    if isinstance(item, dict):
        e.update({"text_hash": text_hash(item.get('text')), "school": _n(provider_of(item, meta)) or None,
                  "program": _n(item.get('program')) or None, "topic": _n(item.get('topic')) or None,
                  "angle": _n(item.get('angle')) or None, "utm_campaign": utm_campaign(item.get('link'))})
        if item.get('image_hash'):
            e['image_hash'] = item['image_hash']
    if cat:
        e['category'] = cat
    if manual:
        e['manual'] = True
    _log(sent).setdefault(week_key(d), []).append({k: v for k, v in e.items() if v is not None})


def prune(sent, now, weeks=8):
    lim = week_key(wib_date(now) - datetime.timedelta(weeks=weeks))
    sent['weekly_posts'] = {k: v for k, v in _log(sent).items() if k >= lim}


def month_mix(sent, now):
    d = wib_date(now)
    pref = d.strftime('%Y-%m')
    c = {}
    for e in entries(sent):
        if e.get('date', '').startswith(pref) and e.get('category'):
            c[e['category']] = c.get(e['category'], 0) + 1
    return c


def sort_key(item, manual, wl, meta, sent=None, now=None, pol=None):
    """manual pemilik dulu; lalu kategori yang paling kurang dari target komposisi bulanan; lalu HE > college > high demand"""
    if item.get('guid') in manual:
        return (0, 0, 0)
    pol = dict(DEFAULT, **(pol or {}))
    now = now or datetime.datetime.now(datetime.timezone.utc)
    cat = content_category(item, pol, wl, wib_date(now), meta)
    if not cat:
        return (2, 0, 9)
    mix = month_mix(sent or {}, now)
    tot = sum(mix.values()) + 1
    deficit = pol['monthly_mix'].get(cat, 0) - mix.get(cat, 0) / tot
    base = {'HE_DIRECT': 0, 'COLLEGE_STUDENTS': 1, 'HIGH_DEMAND': 2, 'COMPARISON': 3}[cat]
    return (1, -round(deficit, 3), base)


def audit(sent, now, guid, decision, reason, kind=None, channel=None, keep=500):
    """audit log keputusan kebijakan (data/buffer-sent.json 'policy_audit', N terakhir)"""
    a = sent.setdefault('policy_audit', [])
    a.append({"at": now.astimezone(WIB).isoformat(timespec='seconds'), "guid": guid, "decision": decision, "reason": reason,
              **({"kind": kind} if kind else {}), **({"channel": channel} if channel else {})})
    del a[:-keep]


def policy_enforced(cfg):
    """True hanya bila weekly_policy.enabled == true DAN mode == "enforce" (setelah audit AQ-040 + persetujuan pemilik)"""
    p = (cfg or {}).get('weekly_policy') or {}
    return bool(p.get('enabled')) and p.get('mode') == 'enforce'
