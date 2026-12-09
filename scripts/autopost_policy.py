"""Kebijakan autopost mingguan (pemilik 10/12/2026 00:56 WIB):
"autopost hanya pick yang bisa lead ... seminggu hanya 4 atau 5 postingan ... promo ke sekolah HE yang kita kerja sama
saja termasuk beberapa college yang kita sudah ada student".

- Whitelist sekolah: data/autopost-whitelist.json (nama + kategori HE/college).
- Satu "postingan" = satu KONTEN (guid) yang dikirim ke beberapa channel/format sekaligus; Story/Reel dari guid yang
  sama tidak menambah hitungan. Dihitung per minggu Senin-Minggu WIB di data/buffer-sent.json (weekly_posts).
- Hanya jenis lead (program:, promo:, dan post: untuk sekolah whitelist) yang boleh dikirim; item manual pemilik
  (owner_manual) selalu boleh pada tanggalnya, bebas dari kuota mingguan & hari tayang, tetap maks. 1 konten per hari.
Fungsi murni (tanpa jaringan) supaya bisa dites: tests/test_autopost_policy.py."""
import datetime, json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WL_P = os.path.join(ROOT, 'data', 'autopost-whitelist.json')
WIB = datetime.timezone(datetime.timedelta(hours=7))
DEFAULT = {"enabled": True, "max_posts_per_week": 5, "max_posts_per_day": 1, "post_days": [0, 2, 4, 5, 6],
           "lead_prefixes": ["program:", "promo:"], "post_prefix_whitelisted": True,
           "cta_patterns": ["pricelist.talentededucationgroup.com", "linktr.ee/talentededucationgroup"]}


def _n(s):
    return ''.join(re.findall(r'[a-z0-9]+', str(s or '').lower().replace('’', "'").replace("'", '')))


def name_keys(name):
    """kunci pencocokan nama sekolah: nama penuh, nama tanpa (...) & tanpa ' - Kota', isi (...) (singkatan/nama panjang)"""
    s = str(name or '')
    base = re.sub(r'\([^)]*\)', ' ', s)
    base = re.sub(r'\s[-–]\s.*$', '', base)
    keys = {_n(s), _n(base)} | {_n(p) for p in re.findall(r'\(([^)]*)\)', s)}
    return {k for k in keys if len(k) >= 3}


def load_whitelist(path=None):
    try:
        d = json.load(open(path or WL_P, encoding='utf-8'))
    except (OSError, ValueError):
        return {"items": []}  # tanpa whitelist = tidak ada sekolah yang lolos (fail closed)
    return d


def category_of(provider, wl):
    """'HE' / 'college' bila sekolah ada di whitelist, selain itu None"""
    pk = name_keys(provider)
    if not pk:
        return None
    for it in wl.get('items', []):
        if pk & name_keys(it.get('name')):
            return it.get('category')
    return None


def wib_date(now):
    return now.astimezone(WIB).date()


def week_key(d):
    y, w, _ = d.isocalendar()
    return '%d-W%02d' % (y, w)


def _log(sent):
    return sent.setdefault('weekly_posts', {})


def counted(sent, guid):
    return any(e.get('guid') == guid for v in _log(sent).values() for e in v)


def week_count(sent, d):
    wk = week_key(d)
    return len(_log(sent).get(wk, [])) + int((sent.get('weekly_legacy') or {}).get(wk, 0))


def day_count(sent, d):
    return sum(1 for e in _log(sent).get(week_key(d), []) if e.get('date') == d.isoformat())


def reserved_dates(manual, social_posts, sent, now, max_age_days=4):
    """tanggal item manual pemilik (hari ini/yang akan datang) yang belum tayang"""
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
            out.add(today.isoformat())  # tertunda dari hari sebelumnya (maks. 1/hari): tetap didahulukan
    return out


def manual_guids(cfg, social_posts=None):
    g = set(cfg.get('owner_manual_guids') or [])
    for p in (social_posts or {}).get('items', []):
        if p.get('owner_manual') and p.get('id'):
            g.add('post:' + p['id'])
    return g


def provider_of(item, meta):
    """nama sekolah untuk satu item feed: dari data (updates.json / social-posts.json) atau baris '🏫 ' di caption program:"""
    p = (meta or {}).get(item.get('guid'))
    if p:
        return p
    m = re.search(r'^\U0001F3EB\s*(.+)$', item.get('text') or '', re.M)
    return m.group(1).strip() if m else None


def gate(item, sent, now, pol, wl, manual, meta, reserved=()):
    """(boleh, alasan). Tidak mengubah state. reserved = tanggal (YYYY-MM-DD) yang dipesan item manual pemilik yang
    belum tayang: autopost lead tidak mengambil hari itu."""
    pol = dict(DEFAULT, **(pol or {}))
    guid = item.get('guid') or ''
    if not pol.get('enabled', True):
        return True, 'policy-off'
    if counted(sent, guid):
        return True, 'konten-sama'  # channel/format lain dari konten yang sudah dihitung
    d = wib_date(now)
    is_manual = guid in manual
    if not is_manual:
        prov = provider_of(item, meta)
        lead = any(guid.startswith(p) for p in pol['lead_prefixes']) or (
            pol.get('post_prefix_whitelisted') and guid.startswith('post:') and category_of(prov, wl))
        if not lead:
            return False, 'bukan-lead'
        if not category_of(prov, wl):
            return False, 'bukan-whitelist'
        if not any(c in (item.get('text') or '') for c in pol['cta_patterns']):
            return False, 'tanpa-cta'
        if d.weekday() not in pol['post_days']:
            return False, 'bukan-hari-tayang'
        if week_count(sent, d) >= int(pol['max_posts_per_week']):
            return False, 'kuota-minggu-penuh'
        if d.isoformat() in set(reserved or ()):
            return False, 'hari-dipesan-manual'
    if day_count(sent, d) >= int(pol['max_posts_per_day']):
        return False, 'kuota-hari-penuh'
    return True, 'manual-pemilik' if is_manual else 'lead'


def record(sent, guid, now, manual=False):
    if counted(sent, guid):
        return
    d = wib_date(now)
    _log(sent).setdefault(week_key(d), []).append({"guid": guid, "date": d.isoformat(), **({"manual": True} if manual else {})})


def prune(sent, now, weeks=6):
    lim = week_key(wib_date(now) - datetime.timedelta(weeks=weeks))
    sent['weekly_posts'] = {k: v for k, v in _log(sent).items() if k >= lim}
    if sent.get('weekly_legacy'):
        sent['weekly_legacy'] = {k: v for k, v in sent['weekly_legacy'].items() if k >= lim}


def sort_key(item, manual, wl, meta):
    """urutan prioritas: manual pemilik dulu, lalu HE partner, lalu college dengan siswa"""
    if item.get('guid') in manual:
        return 0
    return {'HE': 1, 'college': 2}.get(category_of(provider_of(item, meta), wl), 3)
