#!/usr/bin/env python3
"""Send new posts from social-feed*.xml to Buffer via the official Buffer GraphQL API (https://api.buffer.com).
Needs GitHub secret BUFFER_API_KEY (created by the owner at https://publish.buffer.com/settings/api).
Settings: data/social-autopost.json  (mode "draft" = lands in Buffer Drafts for approval, "queue" = Buffer queue).
State: data/buffer-sent.json (what was already sent, per channel). No personal data. Never raises."""
import hashlib
import json, os, re, sys, datetime, email.utils, urllib.request, urllib.error, xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = 'https://api.buffer.com'
KEY = os.environ.get('BUFFER_API_KEY', '').strip()
CFG_P = os.path.join(ROOT, 'data', 'social-autopost.json')
SENT_P = os.path.join(ROOT, 'data', 'buffer-sent.json')
OUTBOX_P = os.path.join(ROOT, 'data', 'buffer-outbox.json')
GUARD_VERSION = 6  # AQ-040 r6: createPost selain sukses ber-id = tidak pasti -> karantina. r5: QA terikat teks akhir per platform + link kanonik + byte SEMUA aset + hak; cek ulang revisi main terkini & Buffer per mutasi
SEND_GATE_VALUE = 'open-guard6'  # AP-R4B-03: nilai gerbang khusus v6. Skrip lama (v3/v4) hanya menerima 'open' -> rollback tidak bisa kirim
CTA_LINE = 'Download app Talented: pricelist.talentededucationgroup.com'
NOW = datetime.datetime.now(datetime.timezone.utc)
REPO = 'talentededucationgroup/teg-tutorial'
PROD_WORKFLOW_REF = REPO + '/.github/workflows/updates-feed.yml@refs/heads/main'
OWN_MEDIA = ('https://info.talentededucationgroup.com/', 'https://talentededucationgroup.github.io/teg-tutorial/')
RELEASE_P = os.path.join(ROOT, 'data', 'buffer-outbox-release.json')  # pelepasan karantina SEKALI PAKAI (lihat valid_release)


def load(p, d):
    """hanya untuk file status opsional (bukan konfigurasi kiriman)"""
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return d


def strict_cfg_obj(cfg):
    """konfigurasi kiriman WAJIB valid & eksplisit: enabled true dan emergency_pause false. Selain itu = tidak ada kiriman."""
    if not isinstance(cfg, dict):
        return 'konfigurasi bukan objek JSON'
    if cfg.get('enabled') is not True:
        return 'enabled bukan true'
    if cfg.get('emergency_pause') is not False:
        return 'emergency_pause tidak eksplisit false (aktif / hilang / rusak)'
    return None


def strict_cfg(p):
    try:
        cfg = json.load(open(p, encoding='utf-8'))
    except Exception as e:
        return None, 'konfigurasi tidak terbaca: ' + type(e).__name__
    err = strict_cfg_obj(cfg)
    return (None, err) if err else (cfg, None)


def production_identity_errors():
    """kirim hanya dari job produksi yang sah + gerbang terpisah (variabel AUTOPOST_SEND_GATE = SEND_GATE_VALUE, di luar kode)"""
    e = os.environ
    errs = []
    if e.get('GITHUB_ACTIONS') != 'true': errs.append('bukan GitHub Actions')
    if e.get('GITHUB_REPOSITORY') != REPO: errs.append('repo bukan ' + REPO)
    if e.get('GITHUB_REF') != 'refs/heads/main': errs.append('ref bukan main')
    if e.get('GITHUB_WORKFLOW_REF') != PROD_WORKFLOW_REF: errs.append('workflow bukan updates-feed.yml@main')
    if e.get('AUTOPOST_SEND_GATE') != SEND_GATE_VALUE: errs.append('AUTOPOST_SEND_GATE tidak ' + SEND_GATE_VALUE)
    if e.get('AUTOPOST_DRY_RUN'): errs.append('AUTOPOST_DRY_RUN')
    return errs


def remote_cfg_ok():
    """cek ulang konfigurasi TERKINI di main (bukan salinan checkout) sebelum SETIAP mutasi; gagal = tidak kirim"""
    tok = os.environ.get('GITHUB_TOKEN', '').strip()
    if not tok:
        return False, 'GITHUB_TOKEN tidak ada'
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/data/social-autopost.json?ref=main',
                                 headers={'Accept': 'application/vnd.github.raw+json', 'Authorization': 'Bearer ' + tok,
                                          'Cache-Control': 'no-cache'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            cfg = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        return False, 'konfigurasi main tidak terbaca: ' + type(e).__name__
    err = strict_cfg_obj(cfg)
    return (err is None), (err or 'ok')


def save_json(p, obj, indent=0):
    """tulis atomik (tmp + fsync + rename)"""
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)


def redact(t):
    t = str(t)
    for sec in (KEY, os.environ.get('OPENAI_API_KEY', '').strip(), os.environ.get('GITHUB_TOKEN', '').strip()):
        if sec and len(sec) >= 8:
            t = t.replace(sec, '[REDACTED]')
    return re.sub(r'(?i)bearer\s+[a-z0-9._\-]{8,}', 'Bearer [REDACTED]', t)


class Ambiguous(Exception):
    """permintaan mungkin sudah diterima Buffer (timeout/putus/respons rusak/sukses parsial) - JANGAN dikirim ulang"""


class FailClosed(Exception):
    """data wajib (daftar post/antrean Buffer, konfigurasi) tidak lengkap - run berhenti tanpa mutasi"""


def norm_text(t):
    """normalisasi: spasi dirapikan + huruf kecil (casefold)"""
    return re.sub(r'\s+', ' ', str(t or '')).strip().casefold()


def fingerprint(channel_id, text):
    """kunci korelasi stabil: channel + teks dinormalisasi. URL media TIDAK dipakai (CDN Buffer menulis ulang URL).
    Teks kosong (Story) tidak punya fingerprint -> hanya kunci outbox yang melindungi (karantina)."""
    nt = norm_text(text)
    if not nt:
        return None
    return hashlib.sha256(f"{channel_id}|{nt}".encode()).hexdigest()[:32]


def upstream_fingerprints(orgs, days=14, pages=40):
    """-> (fps, ids): peta fingerprint/id -> waktu dibuat (UTC). Semua post Buffer (semua status) yang dibuat <= days terakhir. Urut createdAt desc; berhenti bila
    melewati batas tanggal. Paginasi rusak/berulang/melebihi batas/format aneh -> FailClosed (tidak pernah set parsial)."""
    since = NOW - datetime.timedelta(days=days)
    q = """query P($o:OrganizationId!,$a:String){ posts(input:{organizationId:$o, filter:{status:[draft,needs_approval,scheduled,sending,sent,error]}, sort:[{field: createdAt, direction: desc}]}, first:100, after:$a){
      edges{ node{ id channelId text createdAt } } pageInfo{ hasNextPage endCursor } } }"""
    fps, ids = {}, {}
    try:
        for o in orgs:
            after, seen, complete = None, set(), False
            for _ in range(pages):
                d = gql(q, {"o": o['id'], "a": after})['posts']
                edges, pi = d['edges'], d['pageInfo']
                if not isinstance(edges, list) or not isinstance(pi, dict) or not isinstance(pi.get('hasNextPage'), bool):
                    raise FailClosed('format daftar post tidak dikenal')
                oldest = None
                for e in edges:
                    n = e['node']
                    created = datetime.datetime.fromisoformat(str(n['createdAt']).replace('Z', '+00:00'))
                    oldest = created if oldest is None or created < oldest else oldest
                    if created < since:
                        continue
                    ids[n['id']] = created
                    f = fingerprint(n['channelId'], n.get('text'))
                    if f:
                        fps[f] = created
                if not pi['hasNextPage'] or (oldest is not None and oldest < since):
                    complete = True
                    break
                c = pi.get('endCursor')
                if not c or c in seen:
                    raise FailClosed('cursor kosong/berulang')
                seen.add(c); after = c
            if not complete:
                raise FailClosed('paginasi melebihi batas %d halaman' % pages)
    except FailClosed:
        raise
    except Exception as e:
        raise FailClosed('daftar post Buffer tidak terbaca: ' + redact(e)[:200])
    return fps, ids


def cta_ok(kind, svc_name, inp, cfg):
    """CTA baku WAJIB satu baris persis di semua platform. Story tanpa teks hanya bila pemilik menyetujui
    (cfg.story_without_cta_owner_approved=true, dengan tanggal); selain itu ditahan."""
    lines = [l.strip() for l in str(inp.get('text') or '').split('\n')]
    if CTA_LINE in lines:
        return True
    return kind == 'story' and not str(inp.get('text') or '').strip() and cfg.get('story_without_cta_owner_approved') is True


def gql(query, variables=None):
    req = urllib.request.Request(API, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + KEY})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code >= 500 or e.code in (408, 425):
            raise Ambiguous(f'HTTP {e.code}')  # server error: status kiriman tidak pasti
        raise RuntimeError(f'HTTP {e.code}')  # query baca: gagal; mutasi: create_post mengubahnya menjadi Ambiguous
    except Exception as e:  # timeout, koneksi putus, JSON rusak
        raise Ambiguous(redact(e)[:200])
    if not isinstance(out, dict):
        raise Ambiguous('respons bukan objek JSON')
    if out.get('errors'):
        if out.get('data') and any(v for v in (out.get('data') or {}).values()):
            raise Ambiguous('sukses parsial GraphQL: ' + redact(json.dumps(out['errors']))[:200])
        raise RuntimeError(redact(json.dumps(out['errors']))[:400])
    if not isinstance(out.get('data'), dict):
        raise Ambiguous('respons tanpa data')
    return out['data']


def feed(name, text=None):
    try:
        root = ET.fromstring(text) if text is not None else ET.parse(os.path.join(ROOT, name)).getroot()
    except Exception:
        return []
    items = []
    for it in root.iter('item'):
        g = lambda t: (it.findtext(t) or '').strip()
        enc = it.find('enclosure')
        try:
            pub = email.utils.parsedate_to_datetime(g('pubDate'))
        except Exception:
            pub = NOW
        items.append({"guid": g('guid'), "title": g('title'), "link": g('link'), "text": g('description'),
                      "media": enc.get('url') if enc is not None else None, "pub": pub})
    return items


def svc(s):
    s = (s or '').lower()
    for k in ('instagram', 'facebook', 'twitter', 'linkedin', 'google', 'tiktok', 'youtube', 'threads'):
        if k in s:
            return k
    return s


def has_cta(text):
    return CTA_LINE in [l.strip() for l in str(text or '').split('\n')]


def fit_cta(text, limit):
    """potong teks sampai batas platform TANPA kehilangan CTA baku. Hanya bila caption sumber memang memuat CTA persis
    (caption tanpa CTA tidak ditambal di sini: tetap ditahan cta_ok, diperbaiki di generator build_updates.py)."""
    if len(text) <= limit:
        return text
    if not has_cta(text):
        return text[:limit]
    body = '\n'.join(l for l in text.split('\n') if l.strip() != CTA_LINE).strip()
    room = limit - len(CTA_LINE) - 2
    if len(body) > room:
        body = body[:room + 1].rsplit('\n', 1)[0] if '\n' in body[:room + 1] else body[:room].rsplit(' ', 1)[0]
    return body.rstrip()[:room] + '\n\n' + CTA_LINE


def x_text(i):
    """X/Threads maks 280: judul + link (utuh) + CTA baku di baris sendiri. Link tidak pernah dipotong."""
    tail = f"\n{i['link']}" + (f"\n{CTA_LINE}" if has_cta(i['text']) else '')
    t = re.sub(r'^[^\w]+', '', i['title'])
    room = 280 - len(tail)
    if room < 20:
        return ''  # link terlalu panjang -> tanpa teks -> ditahan cta_ok
    return (t if len(t) <= room else t[:room - 1].rsplit(' ', 1)[0] + '…') + tail


def no_hashtags(t):
    return '\n'.join(l for l in t.split('\n') if not l.strip().startswith('#')).strip()


def build(kind, ch, i, cfg):
    """return createPost input or None if this channel does not take this kind"""
    s = svc(ch['service'])
    base = {"channelId": ch['id'], "schedulingType": "automatic",
            "mode": "shareNow" if cfg.get('post_mode') == 'now' and not cfg.get('_draft', True) else "addToQueue"}
    if cfg.get('_draft', True):
        base["saveToDraft"] = True
    if kind == 'feed':
        if s not in ('instagram', 'facebook', 'twitter', 'linkedin', 'google', 'threads'):
            return None
        text = x_text(i) if s in ('twitter', 'threads') else (no_hashtags(i['text']) if s == 'google' else i['text'])
        if s == 'google' and len(text) > 1490:
            text = fit_cta(text, 1490)  # Google Business summary max 1500 chars
        p = dict(base, text=text, assets=[{"image": {"url": i['media']}}])
        if s == 'instagram':
            p['metadata'] = {"instagram": {"type": "post", "shouldShareToFeed": True}}
        elif s == 'facebook':
            p['metadata'] = {"facebook": {"type": "post"}}
        elif s == 'google':
            p['metadata'] = {"google": {"type": "whats_new"}}
        return p
    if kind == 'story':
        # Story sebagai video 9:16 bermusik bila Reel-nya sudah live (pemilik 21/11/2026), selain itu gambar
        if i['media'].lower().endswith('.mp4'):
            asset = {"video": {"url": i['media']}}
        elif i.get('story_video') and cfg.get('story_video', True):
            asset = {"video": {"url": i['story_video']}}
        else:
            asset = {"image": {"url": i['media']}}
        if s == 'instagram' and cfg.get('stories', True):
            return dict(base, text='', assets=[asset],
                        metadata={"instagram": {"type": "story", "shouldShareToFeed": False}})
        if s == 'facebook' and cfg.get('stories', True):
            return dict(base, text='', assets=[asset], metadata={"facebook": {"type": "story"}})
        return None
    if kind == 'reel':
        if not cfg.get('reels', True):
            return None
        a = [{"video": {"url": i['media']}}]
        if s == 'instagram':
            return dict(base, text=i['text'], assets=a, metadata={"instagram": {"type": "reel", "shouldShareToFeed": True}})
        if s == 'facebook':
            return dict(base, text=i['text'], assets=a, metadata={"facebook": {"type": "reel"}})
        if s == 'tiktok':
            return dict(base, text=fit_cta(i['text'], 2000), assets=a)
        if s == 'youtube':
            return dict(base, text=fit_cta(i['text'], 4900), assets=a,
                        metadata={"youtube": {"title": re.sub(r'^[^\w]+', '', i['title'])[:95], "categoryId": "27"}})
    return None


REVIEW_P = os.path.join(ROOT, 'data', 'social-review.json')
OAI = os.environ.get('OPENAI_API_KEY', '').strip()
CHECKLIST = """Kamu PEMERIKSA KEDUA (QA) postingan sosmed Talented Education Group (agen pendidikan luar negeri). Nilai SATU postingan.
Gagal salah satu = bukan LOLOS:
A. Fakta/angka/tanggal di judul, poster & caption harus cocok dengan TEKS SUMBER RESMI yang diberikan (bila ada). Sumber harus domain resmi kampus/pemerintah. Deadline/promo tidak boleh sudah lewat (tanggal hari ini diberikan). Biaya ditulis per semester/term/trimester bila ada biaya.
B. RAHASIA BISNIS: tidak boleh ada nama/link master agent atau agregator mana pun (daftar nama ada di sistem internal; teks yang memuatnya sudah diblok otomatis sebelum QA), portal agen, komisi, harga agen, "potongan agent", catatan internal, data/foto siswa.
C. Tidak ada klaim "pasti visa", "dijamin", jaminan skor, "termurah se-...". "Sponsored" hanya untuk pengiklan berbayar.
D. Poster: logo Talented terlihat, teks tidak terpotong/bertabrakan parah, foto tanpa tulisan mengganggu, tidak menyesatkan.
E. Caption: bahasa Indonesia wajar, ada link resmi bila menyebut ketentuan, penutup Talented ada, maks 3 hashtag, tanpa nomor telepon.
Putusan: LOLOS (siap tayang), REVISI (ada masalah kecil yang harus diperbaiki dulu), TOLAK (salah fakta/rahasia bocor/menyesatkan).
Jawab HANYA JSON: {"verdict":"LOLOS|REVISI|TOLAK","reasons":["..."],"fix":"saran perbaikan singkat atau kosong"}"""


def page_text(url):
    if not url:
        return ''
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (TEG QA bot)'})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read(600000)
            ctype = r.headers.get('Content-Type', '')
        if 'pdf' in ctype or url.lower().endswith('.pdf'):
            try:
                import io
                from pypdf import PdfReader
                return ' '.join((pg.extract_text() or '') for pg in PdfReader(io.BytesIO(raw)).pages[:6])[:9000]
            except Exception:
                return ''
        t = raw.decode('utf-8', 'ignore')
        t = re.sub(r'(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>', ' ', t)
        t = re.sub(r'<[^>]+>', ' ', t)
        return re.sub(r'\s+', ' ', t)[:9000]
    except Exception as e:
        return f'(sumber tidak bisa dibuka: {str(e)[:80]})'


def review(i, cfg):
    """independent check by an OpenAI model (ChatGPT) - returns dict verdict/reasons/fix"""
    import base64, urllib.parse as up
    src = re.findall(r'(?:Ketentuan resmi(?: beasiswa)?|Sumber resmi pemerintah):\s*(https?://\S+)', i['text'])
    stext = page_text(src[0]) if src else ''
    img = None
    if i['media']:
        f = os.path.join(ROOT, 'social', 'cards', up.unquote(i['media'].rsplit('/', 1)[1]))
        if os.path.exists(f):
            img = 'data:image/png;base64,' + base64.b64encode(open(f, 'rb').read()).decode()
    content = [{"type": "text", "text": f"Tanggal hari ini: {NOW.date().isoformat()}\nJUDUL: {i['title']}\nLINK: {i['link']}\n"
                f"CAPTION:\n{i['text']}\n\nSUMBER RESMI ({src[0] if src else 'tidak ada'}):\n{stext or '(tidak ada teks sumber)'}"}]
    if img:
        content.append({"type": "image_url", "image_url": {"url": img}})
    body = {"model": cfg.get('reviewer_model', 'gpt-4o'), "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": CHECKLIST}, {"role": "user", "content": content}]}
    req = urllib.request.Request('https://api.openai.com/v1/chat/completions', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + OAI})
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.load(r)
    v = json.loads(out['choices'][0]['message']['content'])
    v['verdict'] = str(v.get('verdict', 'REVISI')).upper()
    v['checked_at'] = NOW.isoformat(); v['model'] = body['model']; v['source'] = src[0] if src else None
    return v


MUT = """mutation P($input: CreatePostInput!) { createPost(input: $input) {
  __typename
  ... on PostActionSuccess { post { id } }
  ... on MutationError { message } } }"""
# AQ-040 r6 (AP-R5-01/02): tipe penolakan createPost yang TERBUKTI tidak menimbulkan kiriman. SENGAJA KOSONG: kontrak Buffer per tipe
# belum dibuktikan (uji baca live belum ada). Selama kosong, semua jawaban selain sukses ber-id = tidak pasti -> karantina, bukan 'failed'.
# Menambah tipe = perubahan guard: butuh bukti kontrak + audit.
DEFINITE_REJECT = frozenset()


def create_post(inp):
    """TEPAT SATU createPost -> id post. Hanya dua hasil lain: RuntimeError = ditolak pasti (tipe di DEFINITE_REJECT);
    Ambiguous = semua yang lain (HTTP 4xx/5xx, errors GraphQL, data/createPost null, pesan tanpa tipe dikenal, format aneh)."""
    # AQ-040 r7 (AP-R6-02): SELURUH klasifikasi ada di dalam penangkap. Bentuk jawaban apa pun yang tak terduga
    # (mis. __typename berupa list) = Ambiguous, tidak pernah crash dan tidak pernah dianggap 'ditolak'.
    tolak = None
    try:
        r = gql(MUT, {"input": inp})['createPost']
        if not isinstance(r, dict):
            raise Ambiguous('respons createPost tidak dikenal')
        post, tipe, pesan = r.get('post'), r.get('__typename'), r.get('message')
        pid = post.get('id') if isinstance(post, dict) else None
        if isinstance(pid, str) and pid.strip():
            return pid
        if 'post' not in r and isinstance(tipe, str) and tipe in DEFINITE_REJECT and (pesan is None or isinstance(pesan, str)):
            tolak = tipe + ': ' + redact(pesan or '-')[:160]
        else:
            raise Ambiguous('createPost tanpa post id: ' + redact(tipe or pesan or '-')[:120])
    except Ambiguous:
        raise
    except Exception as e:  # termasuk RuntimeError gql: galat GraphQL / 4xx bukan bukti bahwa mutasi tidak terjadi
        raise Ambiguous('tidak pasti: ' + redact(e)[:160])
    raise RuntimeError(tolak)


def queued_counts(orgs):
    """jumlah postingan terjadwal (belum tayang) per channel di Buffer; None bila API tidak bisa dibaca"""
    try:
        counts = {}
        for o in orgs:
            after, seen_c = None, set()
            for _ in range(20):
                d = gql("""query P($o:OrganizationId!,$a:String){ posts(input:{organizationId:$o, filter:{status:[scheduled]}}, first:100, after:$a){ edges{ node{ id channelId } } pageInfo{ hasNextPage endCursor } } }""",
                        {"o": o['id'], "a": after})['posts']
                for e in d['edges']:
                    c = e['node'].get('channelId')
                    counts[c] = counts.get(c, 0) + 1
                if not d['pageInfo']['hasNextPage']:
                    break
                c = d['pageInfo'].get('endCursor')
                if not c or c in seen_c:
                    raise FailClosed('antrean: cursor kosong/berulang')
                seen_c.add(c); after = c
            else:
                raise FailClosed('antrean: paginasi melebihi batas')
        return counts
    except FailClosed:
        raise
    except Exception as e:
        raise FailClosed('antrean Buffer tidak terbaca: ' + redact(e)[:200])


OUTBOX_NOTE = ("Rencana & status kiriman Buffer. planned = dicatat & di-commit ke git SEBELUM mutasi; pending = createPost sedang/"
               "mungkin sudah diterima; quarantined = tidak terbukti ada/tidak ada di Buffer -> TIDAK PERNAH dikirim ulang otomatis "
               "(pemilik melepas lewat data/buffer-outbox-release.json); sent/not_sent/failed = final.")
BLOCKING = ('planned', 'pending', 'quarantined', 'sent')
# status hanya boleh maju; 'sent' final. Transisi lain = bug -> FailClosed (tidak pernah menurunkan 'sent')
NEXT = {'planned': ('pending', 'sent', 'not_sent', 'quarantined', 'released'), 'pending': ('sent', 'failed', 'quarantined', 'released'),
        'quarantined': ('sent', 'released'), 'released': ('planned',), 'not_sent': ('planned',), 'failed': ('planned',), 'sent': ()}


def set_status(ob, new, **kw):
    old = ob.get('status')
    if new != old and new not in NEXT.get(old, ()):
        raise FailClosed(f'transisi status tidak sah: {old} -> {new}')
    ob.update(status=new, **kw)


def sha_obj(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def parse_ts(v):
    """ISO dengan zona waktu, tidak di masa depan (toleransi 5 menit) -> datetime; selain itu None"""
    try:
        d = datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except Exception:
        return None
    if d.tzinfo is None or d > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5):
        return None
    return d


OPEN_LICENSE = re.compile(r'Wikimedia Commons, (CC0|CC BY(-SA)?( \d\.\d)?|Public domain|PD)(?![-\w.])', re.I)


def license_of(guid, log_items, photos=()):
    """bukti lisensi gambar dari log render (data/social-log.json). Di-host TEG saja BUKAN bukti. None = ditahan."""
    rec = next((r for r in reversed(log_items or []) if isinstance(r, dict) and r.get('key') == guid), None)
    if not rec:
        return None
    c = str(rec.get('photo') or '').strip()
    if c == 'tanpa foto' and not rec.get('credit'):
        return 'grafis TEG (tanpa foto)'
    if re.match(r'Foto: Talented\b', c):
        return 'foto milik Talented'
    m = OPEN_LICENSE.search(c)
    if m:
        author = c[len('Foto: '):].split(' / ')[0].strip() if c.startswith('Foto: ') else ''
        hit = [p for p in photos or [] if isinstance(p, dict) and author and author in str(p.get('author') or '')]
        if hit and all(p.get('blocked') for p in hit):
            return None
        return c
    return None  # mis. 'brosur resmi': izin pakai belum tercatat


def media_path(url):
    import urllib.parse as up
    for b in OWN_MEDIA:
        if str(url or '').startswith(b):
            rel = os.path.normpath(up.unquote(url[len(b):].split('?')[0].split('#')[0]))
            if rel.startswith('..') or os.path.isabs(rel):
                return None
            return os.path.join(ROOT, rel)
    return None


def local_sha(url):
    f = media_path(url)
    try:
        return hashlib.sha256(open(f, 'rb').read()).hexdigest()
    except Exception:
        return None


def live_sha(url):
    """hash byte yang benar-benar dilayani situs (yang akan diambil Buffer)"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'Cache-Control': 'no-cache'}), timeout=60) as r:
            return hashlib.sha256(r.read(60_000_000)).hexdigest()
    except Exception:
        return None


def asset_url(inp):
    a = (inp.get('assets') or [{}])[0]
    return (a.get('image') or a.get('video') or {}).get('url')


def asset_urls(inp):
    """AP-R4B-01: URL SEMUA aset (gambar/video, termasuk video alternatif Story). None bila ada aset tanpa URL"""
    out = []
    for a in (inp or {}).get('assets') or []:
        u = ((a.get('image') or a.get('video') or {}) if isinstance(a, dict) else {}).get('url')
        if not u:
            return None
        out.append(u)
    return out or None


def media_shas(inp, getter):
    """sha256 byte setiap aset lewat getter (lokal/main/situs). None bila SATU saja tidak terbaca (gagal-tertutup)"""
    us = asset_urls(inp)
    if not us:
        return None
    out = [getter(u) for u in us]
    return out if all(out) else None


def canonical_link(u):
    """AP-R4B-01: tujuan link kanonik - https, host huruf kecil, port bawaan & fragmen dibuang, tanpa spasi/kredensial.
    None = tidak sah (ditahan)."""
    import urllib.parse as up
    s_ = str(u or '').strip()
    if not s_ or any(c.isspace() for c in s_):
        return None
    try:
        p_ = up.urlsplit(s_)
        port = p_.port
    except Exception:
        return None
    if p_.scheme.lower() != 'https' or not p_.hostname or p_.username or p_.password:
        return None
    host = p_.hostname.lower().rstrip('.')
    return up.urlunsplit(('https', host + (f':{port}' if port and port != 443 else ''), p_.path or '/', p_.query, ''))


def approval_sha(guid, kind, sv, title, link, inp, media_sha, lic):
    """sidik SATU kiriman persis seperti akan tayang di satu platform: teks akhir + metadata + link kanonik +
    URL & byte (sha256) SEMUA aset (termasuk video alternatif Story) + hak/lisensi"""
    return sha_obj({"guard": 5, "guid": guid, "kind": kind, "service": sv, "title": title, "link": link,
                    "link_canonical": canonical_link(link), "text": inp.get('text'), "assets": inp.get('assets'),
                    "asset_urls": asset_urls(inp), "metadata": inp.get('metadata'), "media_sha256": media_sha, "license": lic})


def qa_issue(rv, rendered_at, guid, kind, sv, title, link, inp, media_sha, lic, max_h=72):
    """None bila putusan QA masih berlaku untuk isi PERSIS ini; selain itu alasan ditahan"""
    if not isinstance(rv, dict) or rv.get('verdict') != 'LOLOS':
        return 'qa_bukan_lolos'
    if canonical_link(link) is None:
        return 'link_tidak_kanonik'
    if sv in ('twitter', 'threads') and link not in str(inp.get('text') or '').split('\n'):
        return 'link_x_tidak_utuh'  # link X/Threads wajib utuh di barisnya sendiri (tidak pernah dipotong)
    if isinstance(media_sha, str) or (isinstance(media_sha, list) and len(media_sha) != len(asset_urls(inp) or [])):
        return 'media_tidak_terbaca'
    chk, ren = parse_ts(rv.get('checked_at')), parse_ts(rendered_at)
    if not chk:
        return 'qa_waktu_tidak_sah'
    if not ren:
        return 'render_tidak_tercatat'
    if chk < ren:
        return 'qa_basi'
    if not isinstance(max_h, (int, float)) or chk < NOW - datetime.timedelta(hours=max_h):
        return 'qa_kedaluwarsa'
    if not media_sha:
        return 'media_tidak_terbaca'
    if not lic:
        return 'lisensi_tidak_terbukti'
    if (rv.get('approved') or {}).get(f'{kind}|{sv}') != approval_sha(guid, kind, sv, title, link, inp, media_sha, lic):
        return 'qa_bukan_untuk_isi_ini'
    return None


SERVICES = ('instagram', 'facebook', 'twitter', 'linkedin', 'google', 'tiktok', 'youtube', 'threads')


def stamp(guid, rv, cfg, rendered_at, log_items, photos, kinds=('feed', 'story', 'reel')):
    """dipanggil pemeriksa QA SETELAH melihat poster/caption: ikat putusan LOLOS ke isi persis per jenis & platform"""
    if rv.get('verdict') != 'LOLOS':
        return 'putusan bukan LOLOS'
    chk, ren = parse_ts(rv.get('checked_at')), parse_ts(rendered_at)
    if not chk or not ren or chk < ren:
        return 'checked_at/rendered_at tidak sah atau putusan lebih lama dari render'
    lic = license_of(guid, log_items, photos)
    if not lic:
        return 'lisensi gambar tidak terbukti'
    out, c = {}, dict(cfg, _draft=False)
    for kind in kinds:
        for i in feed({'feed': 'social-feed.xml', 'story': 'social-feed-story.xml', 'reel': 'social-feed-reels.xml'}[kind]):
            if i['guid'] != guid or not i['media']:
                continue
            if kind == 'story' and i['media'].endswith('%20Story.png'):
                alt = i['media'][:-len('%20Story.png')] + '%20Reel.mp4'
                i['story_video'] = alt if local_sha(alt) else None
            for sv in SERVICES:
                inp = build(kind, {'id': '-', 'service': sv}, i, c)
                ms = media_shas(inp, local_sha) if inp else None
                if ms:
                    out[f'{kind}|{sv}'] = approval_sha(guid, kind, sv, i['title'], i['link'], inp, ms, lic)
    if not out:
        return 'isi/media tidak ditemukan di feed'
    rv['approved'] = out; rv['license'] = lic
    return None


def read_main(path, rev=None, binary=False):
    """isi berkas di revisi main yang DIPATOK (rev) atau origin/main terkini - bukan salinan checkout. Gagal = exception -> tidak kirim"""
    import subprocess
    out = subprocess.run(['git', 'show', f'{rev or "origin/main"}:{path}'], cwd=ROOT, check=True, timeout=60, capture_output=True).stdout
    return out if binary else out.decode('utf-8')


def fetch_main():
    import subprocess
    subprocess.run(['git', 'fetch', '-q', 'origin', 'main'], cwd=ROOT, check=True, timeout=60)


def main_rev():
    """SHA commit origin/main setelah fetch terakhir (dipakai untuk mematok SATU revisi per pemeriksaan)"""
    import subprocess
    r = subprocess.run(['git', 'rev-parse', 'origin/main'], cwd=ROOT, check=True, timeout=30, capture_output=True).stdout.decode().strip()
    if not re.fullmatch(r'[0-9a-f]{40}', r):
        raise FailClosed('revisi main tidak sah')
    return r


def main_media_sha(url, rev):
    """sha256 byte media di revisi main yang dipatok (bukan checkout)"""
    import urllib.parse as up
    for b in OWN_MEDIA:
        if str(url or '').startswith(b):
            rel = os.path.normpath(up.unquote(url[len(b):].split('?')[0].split('#')[0])).replace(os.sep, '/')
            if rel.startswith('..') or os.path.isabs(rel):
                return None
            try:
                return hashlib.sha256(read_main(rel, rev, binary=True)).hexdigest()
            except Exception:
                return None
    return None


def release_key(ob, k):
    return f"{k}#{ob.get('attempt')}"


def valid_release(r, k, ob, consumed):
    """pelepasan karantina: terikat pada SATU upaya (attempt), pernah dipakai = hangus, dibuat setelah upaya itu"""
    if not isinstance(r, dict) or not all(str(r.get(x) or '').strip() for x in ('id', 'key', 'attempt', 'approved_by', 'approved_at', 'reason')):
        return False
    at, tried = parse_ts(r['approved_at']), parse_ts(ob.get('sent_at') or ob.get('at'))
    return (r['key'] == k and r['attempt'] == ob.get('attempt') and r['id'] not in consumed and release_key(ob, k) not in
            {c.get('ref') for c in consumed.values()} and bool(at and tried and at >= tried))


def run_id():
    return f"{os.environ.get('GITHUB_RUN_ID', 'local')}.{os.environ.get('GITHUB_RUN_ATTEMPT', '0')}"


def load_outbox():
    if not os.path.exists(OUTBOX_P):
        return {"note": OUTBOX_NOTE, "items": {}}
    try:
        ob = json.load(open(OUTBOX_P, encoding='utf-8'))
        assert isinstance(ob.get('items'), dict)
        ob['note'] = OUTBOX_NOTE
        return ob
    except Exception:
        raise FailClosed('outbox rusak/tidak terbaca')


def get_channels(cfg):
    orgs = gql("query { account { organizations { id name } } }")['account']['organizations']
    chans = []
    for o in orgs:
        chans += gql("query C($o: OrganizationId!) { channels(input: {organizationId: $o}) { id name displayName service isQueuePaused } }",
                     {"o": o['id']})['channels']
    allow = set(cfg.get('services') or [])
    # ATURAN CHANNEL pemilik 29/11/2026: konten TEG HANYA ke channel di daftar izin ini (akun juga memuat bisnis lain).
    TEG_ALLOWED = {
        '6aff3375ece6dfde5f221ba1', '6aff3375ece6dfde5f221ba2', '6aff3375ece6dfde5f221ba3', '6aff3375ece6dfde5f221ba4',  # Google Business TEG
        '6aff319cece6dfde5f2206b4',  # Facebook
        '6aff3157ece6dfde5f2203ab',  # Instagram
        '6aff32d7ece6dfde5f22151d',  # LinkedIn
        '6aff31ffece6dfde5f220b47',  # YouTube
        '6aff3328ece6dfde5f221865',  # X
        '6aff3a05ece6dfde5f22802a',  # TikTok
    }
    TEG_FORBIDDEN = {'6b09def98541f09ecbc6f2a0', '6b09def98541f09ecbc6f2a1'}  # Toko SHINJUN Elektronik, Bengkel Las Bintang Samudra
    dropped = [(c['id'], c.get('displayName') or c.get('name')) for c in chans if c['id'] not in TEG_ALLOWED or c['id'] in TEG_FORBIDDEN]
    if dropped:
        print('channels dropped (not in TEG allowlist):', dropped)
    chans = [c for c in chans if c['id'] in TEG_ALLOWED and c['id'] not in TEG_FORBIDDEN]
    chans = [c for c in chans if not c.get('isQueuePaused') and (not allow or svc(c['service']) in allow)]
    return orgs, chans


def reconcile(outbox, up_fps, up_ids, rid):
    """status belum final dari run LAIN -> sent bila terbukti ada di Buffer; selain itu quarantined (tidak dikirim ulang).
    Pelepasan hanya lewat {"releases":[{id,key,attempt,approved_by,approved_at,reason}]}, sekali pakai per upaya."""
    rel = [r for r in (load(RELEASE_P, {}) or {}).get('releases') or []]
    used = outbox.setdefault('consumed_releases', {})
    stat = {'sent': 0, 'quarantined': 0, 'released': 0}
    for k, ob in outbox['items'].items():
        st = ob.get('status')
        if st in ('planned', 'pending', 'quarantined') and ob.get('run') != rid:
            created = up_ids.get(ob.get('post_id')) or up_fps.get(ob.get('fp'))
            r = next((r for r in rel if valid_release(r, k, ob, used)), None)
            if created:
                set_status(ob, 'sent', reconciled_at=NOW.isoformat(), accepted_at=created.isoformat()); stat['sent'] += 1
            elif r:
                used[r['id']] = {"ref": release_key(ob, k), "at": NOW.isoformat(), "approved_by": r['approved_by'], "reason": r['reason']}
                set_status(ob, 'released', reconciled_at=NOW.isoformat(), release_id=r['id']); stat['released'] += 1
            else:
                if st != 'quarantined':
                    set_status(ob, 'quarantined', quarantined_at=NOW.isoformat())
                stat['quarantined'] += 1
    return stat


def rebook(outbox, sent, AP, pol, wl, meta):
    """kiriman 'sent' yang belum masuk pembukuan (crash antara mutasi & simpan status, atau baru terbukti lewat rekonsiliasi)
    dihitung ke kuota pada tanggal DITERIMA, sebelum rencana baru dibuat. Idempoten."""
    n = 0
    for k, ob in outbox['items'].items():
        if ob.get('status') == 'sent' and not ob.get('booked'):
            it = ob.get('plan')
            if it:
                n += apply_book(sent, AP, pol, wl, meta, it, it['sv'], parse_ts(ob.get('accepted_at') or ob.get('sent_at')))
            elif k not in sent.setdefault('sent', []):
                sent['sent'].append(k)
            ob['booked'] = True
    return n


def uncertain_today(outbox, skip=None):
    """kiriman berstatus tidak pasti hari ini tetap memakan kuota (mungkin sudah tayang)"""
    d = NOW.date().isoformat()
    return [ob['plan'] for k, ob in outbox['items'].items() if k != skip and ob.get('status') in ('pending', 'quarantined') and ob.get('plan')
            and str(ob.get('sent_at') or ob.get('at') or '')[:10] == d]


def select(cfg, pol, AP, wl, approvals, manual, meta, reserved, sent, chans, queued, up_fps, outbox, skipped, audited, errors, waiting, reviews):
    """pilih kiriman (logika pemilihan lama) -> daftar rencana. TIDAK ada mutasi & TIDAK mengubah file status."""
    done = set(sent.get('sent', []))
    blocked_keys = {k for k, v in outbox['items'].items() if v.get('status') in BLOCKING}
    blocked_fps = {v.get('fp') for v in outbox['items'].values() if v.get('status') in BLOCKING and v.get('fp')}
    import time
    def live(u):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, method='HEAD'), timeout=20) as r:
                return r.status == 200
        except Exception:
            return False
    want = {i['media'] for f in ('social-feed.xml', 'social-feed-story.xml', 'social-feed-reels.xml') for i in feed(f)
            if i['media'] and i['pub'] <= NOW and (NOW - i['pub']).days <= int(cfg.get('max_age_days', 10))}
    deadline = time.time() + int(os.environ.get('WAIT_MEDIA_SECONDS', '0') or 0)
    ready = {u for u in want if live(u)}
    while len(ready) < len(want) and time.time() < deadline:
        time.sleep(20)
        ready |= {u for u in want - ready if live(u)}
    if len(ready) < len(want):
        print(f'media not live yet: {len(want) - len(ready)} (will retry next run)')
    limit = int(cfg.get('max_per_run', 6))
    day_total_cap = int(cfg.get('max_posts_per_day_total', 8))  # batas anggaran harian keras (semua channel)
    auto = cfg.get('mode') == 'auto_reviewed'
    prio = cfg.get('priority', {})
    cf = cfg.get('country_focus', {})
    focus = {c.upper() for c in cf.get('priority', ['AU', 'CA', 'NZ', 'JP', 'KR'])}
    ALIAS = {'AUSTRALIA': 'AU', 'KANADA': 'CA', 'CANADA': 'CA', 'NEW ZEALAND': 'NZ', 'SELANDIA BARU': 'NZ', 'JEPANG': 'JP',
             'JAPAN': 'JP', 'KOREA': 'KR', 'KOREA SELATAN': 'KR', 'SOUTH KOREA': 'KR', 'AU & NZ': 'AU'}
    upd = {x['id']: x.get('country') for x in load(os.path.join(ROOT, 'data', 'updates.json'), {}).get('items', []) if isinstance(x, dict) and x.get('id')}
    def ctry(i):
        c = upd.get(i['guid'])
        if not c:
            return None
        c = str(c).strip().upper()
        return ALIAS.get(c, c)
    def other(i):
        c = ctry(i)
        return c is not None and c not in focus and c != 'ANY'
    def score(kind, i):
        rv = reviews['items'].get(i['guid']) or {}
        base = next((int(v) for k, v in prio.items() if i['guid'].startswith(k)), int(prio.get('default', 50)))
        c = ctry(i)
        if c in focus:
            base += int(cf.get('priority_bonus', 15))
        elif other(i):
            base -= int(cf.get('other_penalty', 30))
        q = rv.get('score')
        jit = int(cfg.get('random_jitter', 0))
        if jit:
            base += int(hashlib.sha1((i['guid'] + NOW.date().isoformat()).encode()).hexdigest()[:6], 16) % (2 * jit + 1) - jit
        return base + (int(q) - 3) * 10 if isinstance(q, (int, float)) else base, -(NOW - i['pub']).total_seconds()
    log_items = (load(os.path.join(ROOT, 'data', 'social-log.json'), {}) or {}).get('items', [])
    photos = (load(os.path.join(ROOT, 'data', 'social-photos.json'), {}) or {}).get('items', [])
    cfg_sha = sha_obj({k: v for k, v in cfg.items() if not k.startswith('_')})
    media_cache = {}
    rendered = {r['key']: r.get('rendered_at') for r in log_items if isinstance(r, dict) and r.get('rendered_at')}
    today = NOW.date().isoformat()
    oth_day = list(sent.get('daily_other', {}).get(today, []))
    oth_max = int(cf.get('other_max_per_day', 1))
    kinds_order = {'reel': 0, 'feed': 1, 'story': 2}
    feeds = {kind: feed(fname) for kind, fname in (('feed', 'social-feed.xml'), ('story', 'social-feed-story.xml'), ('reel', 'social-feed-reels.xml'))}
    reel_guids = {i['guid'] for i in feeds['reel']}
    share = float(cfg.get('reel_share', 0))
    def fmt(i):
        if not share or i['guid'] not in reel_guids:
            return None
        h = int(hashlib.sha1((i['guid'] + '|fmt|' + NOW.date().isoformat()).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        return 'reel' if h < share else 'feed'
    cands = []
    for kind in ('feed', 'story', 'reel'):
        for i in feeds[kind]:
            f = fmt(i)
            if f and kind in ('feed', 'reel') and kind != f and not i['guid'].startswith('video:'):
                continue
            cands.append((score(kind, i), kinds_order[kind], kind, i))
    cands.sort(key=lambda c: (AP.sort_key(c[3], manual, wl, meta, sent, NOW, pol), -c[0][0], -c[0][1], c[1]))
    max_q = int(cfg.get('max_queue_per_channel', 2))
    max_age = int(cfg.get('max_age_days', 10))
    min_q = int(cfg.get('min_quality_score', 3))
    day = dict(sent.get('daily', {}).get(today, {}))
    for u in uncertain_today(outbox):
        day[u['ck']] = day.get(u['ck'], 0) + 1
    day_total = sum(day.values())
    pday_all = {k: list(v) for k, v in (sent.get('daily_prefix', {}).get(today, {}) or {}).items()}
    wk = '%d-W%02d' % NOW.isocalendar()[:2]
    pweek_all = {k: list(v) for k, v in (sent.get('weekly_prefix', {}).get(wk, {}) or {}).items()}
    run_count, plan, planned_fps = {}, [], set()
    sim_sent = json.loads(json.dumps(sent, default=str))  # salinan untuk simulasi kuota mingguan; file asli tidak diubah
    for (sc, _), _o, kind, i in cands:
        if not i['media'] or i['media'] not in ready or i['pub'] > NOW or (NOW - i['pub']).days > max_age:
            continue
        if not i['media'].startswith(OWN_MEDIA):
            skipped['media_bukan_milik_teg'] = skipped.get('media_bukan_milik_teg', 0) + 1
            continue  # lisensi: hanya media yang dibuat/di-host TEG sendiri
        if i['guid'] in set(cfg.get('do_not_post') or []):
            continue
        if i['guid'].startswith('news:') and (NOW - i['pub']).days > int(cfg.get('news_max_age_days', 1)):
            continue
        ok_, why_ = AP.gate(i, sim_sent, NOW, pol, wl, manual, meta, reserved, approvals)
        if not ok_:
            if i['guid'] not in audited:
                audited.add(i['guid']); AP.audit(sent, NOW, i['guid'], 'tahan', why_, kind)
            skipped[why_] = skipped.get(why_, 0) + 1
            continue
        if kind == 'story' and i['media'].endswith('%20Story.png'):
            alt = i['media'][:-len('%20Story.png')] + '%20Reel.mp4'
            i['story_video'] = alt if (alt in ready or live(alt)) else None  # byte video diverifikasi lewat hash (qa_issue)
        # QA WAJIB untuk SETIAP kiriman otomatis (termasuk instant): verdict LOLOS yang lebih baru dari render terakhir
        # dan terikat ke isi persis per platform (qa_issue, di bawah, setelah teks akhir dibangun)
        rv = reviews['items'].get(i['guid'])
        ra = rendered.get(i['guid'])
        if rv and (not parse_ts(rv.get('checked_at')) or (parse_ts(ra) and parse_ts(rv['checked_at']) < parse_ts(ra))):
            print('QA stale (kartu dibuat ulang setelah dicek):', i['guid'])
            rv = None
        if not rv and kind == 'feed' and OAI:
            try:
                rv = review(i, cfg); reviews['items'][i['guid']] = rv
                rv['stamp_issue'] = stamp(i['guid'], rv, cfg, ra, log_items, photos, kinds=('feed',))  # yang dilihat pemeriksa hanya feed
                print('review', i['guid'], rv['verdict'], '; '.join(rv.get('reasons', []))[:200])
            except Exception as e:
                errors.append(f"review/{i['guid']}: {redact(e)[:160]}"); continue
        if not rv:
            waiting.add(i['guid'])
            continue
        if rv.get('verdict') != 'LOLOS':
            continue
        if isinstance(rv.get('score'), (int, float)) and rv['score'] < min_q:
            continue
        # instant_prefixes TIDAK lagi melewati QA (AQ-040 r2 AP-R2-04); hanya urutan prioritas lewat skor
        cfg['_draft'] = not (auto or cfg.get('mode') == 'queue')
        cfg_post = dict(cfg)
        if other(i) and not any(i['guid'].startswith(x) for x in cf.get('other_allowed_prefixes', ['promo:', 'scholarship:', 'program:'])):
            continue
        if other(i) and i['guid'] not in oth_day and len(oth_day) >= oth_max:
            continue
        pfx = next((p_ for p_ in (cfg.get('max_items_per_day_by_prefix') or {}) if i['guid'].startswith(p_)), None)
        pday = pday_all.setdefault(pfx, []) if pfx else None
        if pfx and i['guid'] not in pday and len(pday) >= int(cfg['max_items_per_day_by_prefix'][pfx]):
            continue
        wpfx = next((p_ for p_ in (cfg.get('max_items_per_week_by_prefix') or {}) if i['guid'].startswith(p_)), None)
        pweek = pweek_all.setdefault(wpfx, []) if wpfx else None
        if wpfx and i['guid'] not in pweek and len(pweek) >= int(cfg['max_items_per_week_by_prefix'][wpfx]):
            continue
        for ch in chans:
            k = f"{i['guid']}|{kind}|{ch['id']}"
            if k in done or k in blocked_keys:
                continue
            if kind in ('feed', 'reel') and f"{i['guid']}|{'reel' if kind == 'feed' else 'feed'}|{ch['id']}" in done:
                continue
            sv = svc(ch['service'])
            ck = ch['id'] + '|' + kind
            cap = (cfg.get('daily_caps_by_kind', {}).get(kind) or {}).get(sv)
            if cap is not None and day.get(ck, 0) >= int(cap):
                continue
            if run_count.get(ck, 0) >= int(cfg.get('max_per_channel_per_run', 1)):
                continue
            if cfg_post.get('post_mode') != 'now' and kind != 'story' and queued.get(ch['id'], 0) >= max_q:
                continue
            if len(plan) >= limit or day_total >= day_total_cap:
                continue
            inp = build(kind, ch, i, cfg_post)
            if not inp:
                continue
            if not cta_ok(kind, sv, inp, cfg):
                skipped['cta_tidak_persis'] = skipped.get('cta_tidak_persis', 0) + 1
                continue
            def verified(mu):
                if mu not in media_cache:
                    ls = local_sha(mu)
                    media_cache[mu] = ls if ls and live_sha(mu) == ls else None  # byte di situs harus sama dengan yang diperiksa
                return media_cache[mu]
            qi = qa_issue(rv, ra, i['guid'], kind, sv, i['title'], i['link'], inp, media_shas(inp, verified), license_of(i['guid'], log_items, photos), cfg.get('qa_max_age_hours', 72))
            if qi:
                skipped[qi] = skipped.get(qi, 0) + 1
                if qi == 'qa_bukan_untuk_isi_ini' or qi.startswith('qa_'):
                    waiting.add(i['guid'])
                continue
            fp = fingerprint(ch['id'], inp.get('text'))
            if fp and (fp in up_fps or fp in blocked_fps or fp in planned_fps):
                print('lewati: konten identik sudah ada/terkarantina/direncanakan di channel ini ->', k)
                continue
            item_rec = {x: (i[x].isoformat() if x == 'pub' else i[x]) for x in i if x in ('guid', 'title', 'link', 'text', 'media', 'pub', 'program', 'topic', 'angle', 'image_hash', 'content_category')}
            plan.append({"key": k, "fp": fp, "inp": inp, "cfg_sha": cfg_sha, "channel_id": ch['id'], "kind": kind, "sv": sv, "ck": ck, "pfx": pfx, "wpfx": wpfx,
                         "other": other(i), "manual": i['guid'] in manual, "why": why_, "item": item_rec, "score": sc})
            if fp:
                planned_fps.add(fp)
            day[ck] = day.get(ck, 0) + 1; day_total += 1
            run_count[ck] = run_count.get(ck, 0) + 1
            if kind != 'story':
                queued[ch['id']] = queued.get(ch['id'], 0) + 1
            if other(i) and i['guid'] not in oth_day:
                oth_day.append(i['guid'])
            if pfx and i['guid'] not in pday:
                pday.append(i['guid'])
            if wpfx and i['guid'] not in pweek:
                pweek.append(i['guid'])
            AP.record(sim_sent, i, NOW, manual=i['guid'] in manual,
                      cat=AP.content_category(i, dict(AP.DEFAULT, **pol), wl, AP.wib_date(NOW), meta), meta=meta)
    return plan


def common(phase):
    """gerbang bersama. Mengembalikan (cfg, DRY, alasan) atau melempar FailClosed."""
    cfg, err = strict_cfg(CFG_P)
    if err:
        return None, True, err
    ident = production_identity_errors()
    pol_ok = (cfg.get('weekly_policy') or {}).get('enabled') is True and (cfg.get('weekly_policy') or {}).get('mode') == 'enforce'
    why = []
    if ident:
        why += ident
    if not pol_ok:
        why.append('weekly_policy belum enforce')
    if cfg.get('dry_run'):
        why.append('cfg.dry_run')
    return cfg, bool(why), '; '.join(why)


IMMUTABLE_AT_SEND = ('data/buffer-outbox.json', 'scripts/post_to_buffer.py', 'scripts/autopost_policy.py', 'data/social-autopost.json')


def git_plan_committed():
    """rencana harus sudah tersimpan di origin/main sebelum mutasi apa pun, dan skrip + kebijakan + config yang berjalan = origin/main"""
    import subprocess
    try:
        subprocess.run(['git', 'fetch', '-q', 'origin', 'main'], cwd=ROOT, check=True, timeout=60)
        r = subprocess.run(['git', 'diff', '--quiet', 'origin/main', '--', *IMMUTABLE_AT_SEND], cwd=ROOT, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def apply_book(sent, AP, pol, wl, meta, it, sv_, when=None):
    """pembukuan kuota/riwayat HANYA setelah kiriman terbukti diterima; idempoten per kunci; memakai tanggal diterima"""
    NOW = when or globals()['NOW']
    today = NOW.astimezone(datetime.timezone.utc).date().isoformat()
    i = dict(it['item']); guid = i['guid']
    sent.setdefault('sent', [])
    if it['key'] in sent['sent']:
        return 0
    sent['sent'].append(it['key'])
    AP.record(sent, i, NOW, manual=it['manual'], cat=AP.content_category(i, dict(AP.DEFAULT, **pol), wl, AP.wib_date(NOW), meta), meta=meta)
    AP.audit(sent, NOW, guid, 'kirim', it.get('why'), it['kind'], sv_)
    d = sent.setdefault('daily', {}).setdefault(today, {})
    d[it['ck']] = d.get(it['ck'], 0) + 1
    if it['other']:
        lst = sent.setdefault('daily_other', {}).setdefault(today, [])
        if guid not in lst: lst.append(guid)
    if it['pfx']:
        lst = sent.setdefault('daily_prefix', {}).setdefault(today, {}).setdefault(it['pfx'], [])
        if guid not in lst: lst.append(guid)
    if it['wpfx']:
        wk = '%d-W%02d' % NOW.isocalendar()[:2]
        lst = sent.setdefault('weekly_prefix', {}).setdefault(wk, {}).setdefault(it['wpfx'], [])
        if guid not in lst: lst.append(guid)
    return 1


FEED_FILE = {'feed': 'social-feed.xml', 'story': 'social-feed-story.xml', 'reel': 'social-feed-reels.xml'}
# AP-R4B-02: berkas yang dibaca dari SATU revisi main terkini sebelum setiap mutasi (QA, feed, persetujuan, rencana, config,
# kebijakan & pembukuan kuota). Kode yang berjalan juga harus identik dengan revisi itu.
MAIN_JSON = ('data/social-autopost.json', 'data/buffer-outbox.json', 'data/social-review.json', 'data/social-approvals.json',
             'data/social-log.json', 'data/social-photos.json', 'data/buffer-sent.json', 'data/social-posts.json', 'data/updates.json')
MAIN_CODE = ('scripts/post_to_buffer.py', 'scripts/autopost_policy.py')
UNCERTAIN = ('planned', 'pending', 'quarantined')


def main_snapshot(rev, kind):
    snap = {p_: json.loads(read_main(p_, rev)) for p_ in MAIN_JSON}
    snap['feed'] = feed(None, read_main(FEED_FILE[kind], rev))
    snap['code'] = {p_: hashlib.sha256(read_main(p_, rev, binary=True)).hexdigest() for p_ in MAIN_CODE}
    return snap


def running_code_sha(AP):
    out = {}
    for p_, f in (('scripts/post_to_buffer.py', os.path.abspath(__file__)), ('scripts/autopost_policy.py', getattr(AP, '__file__', ''))):
        try:
            out[p_] = hashlib.sha256(open(f, 'rb').read()).hexdigest()
        except Exception:
            out[p_] = None
    return out


def conservative_day(k, ob, sent, outbox, sent_main, outbox_main):
    """AP-R4B-02: kuota hari ini = maksimum (pembukuan lokal, pembukuan main) per channel/jenis + setiap kiriman yang statusnya
    tidak pasti (pending/karantina, dan rencana run LAIN) di outbox lokal maupun main. Tiap kunci dihitung sekali."""
    today = NOW.date().isoformat()
    a = (sent.get('daily') or {}).get(today) or {}
    b = (sent_main.get('daily') or {}).get(today) or {}
    day = {c: max(int(a.get(c, 0) or 0), int(b.get(c, 0) or 0)) for c in set(a) | set(b)}
    seen = set()
    for src, sts in ((outbox.get('items') or {}, ('pending', 'quarantined')), (outbox_main.get('items') or {}, UNCERTAIN)):
        for k2, o2 in src.items():
            if k2 == k or k2 in seen or not isinstance(o2, dict) or not isinstance(o2.get('plan'), dict):
                continue
            if o2.get('status') not in sts or (o2.get('status') == 'planned' and o2.get('run') == ob.get('run')):
                continue
            if str(o2.get('sent_at') or o2.get('at') or '')[:10] != today:
                continue
            seen.add(k2)
            ck = o2['plan'].get('ck')
            day[ck] = day.get(ck, 0) + 1
    return day


def check_main(k, ob, it, snap, running, sent, outbox, AP, wl):
    """semua pemeriksaan terhadap SATU revisi main. None = lolos; selain itu (aksi, alasan)"""
    kind, sv, guid = it['kind'], it['sv'], it['item']['guid']
    cfg = snap['data/social-autopost.json']
    err = strict_cfg_obj(cfg)
    if err:
        return 'stop', 'gerbang konfigurasi main: ' + err
    wp = cfg.get('weekly_policy') or {}
    if wp.get('enabled') is not True or wp.get('mode') != 'enforce' or cfg.get('dry_run'):
        return 'stop', 'kebijakan main tidak enforce / dry_run'
    if sha_obj(cfg) != it.get('cfg_sha'):
        return 'stop', 'konfigurasi main berubah sejak rencana'
    if any(running.get(p_) != snap['code'].get(p_) or not running.get(p_) for p_ in MAIN_CODE):
        return 'stop', 'kode yang berjalan tidak identik dengan main terkini (skrip/kebijakan)'
    ob_main = snap['data/buffer-outbox.json']
    main_ob = (ob_main.get('items') or {}).get(k) or {}
    if main_ob.get('plan_sha') != ob['plan_sha'] or main_ob.get('attempt') != ob.get('attempt') or main_ob.get('status') != 'planned' \
            or main_ob.get('run') != ob.get('run'):
        return 'stop', 'rencana di main tidak sama'
    for k2, o2 in (ob_main.get('items') or {}).items():  # run bersaing: konten sama di channel sama sedang direncanakan/dikirim
        if k2 != k and isinstance(o2, dict) and ob.get('fp') and o2.get('fp') == ob['fp'] and o2.get('status') in BLOCKING:
            return 'hold', 'run_bersaing: konten identik di outbox main (' + str(o2.get('status')) + ')'
    if guid in set(cfg.get('do_not_post') or []):
        return 'hold', 'do_not_post'
    cur = [x for x in snap['feed'] if x['guid'] == guid]
    if len(cur) != 1 or any(cur[0][x] != it['item'].get(x) for x in ('title', 'link', 'text', 'media')):
        return 'hold', 'isi feed berubah/hilang sejak rencana'
    sent_main = snap['data/buffer-sent.json']
    day = conservative_day(k, ob, sent, outbox, sent_main, ob_main)
    cap = (cfg.get('daily_caps_by_kind', {}).get(kind) or {}).get(sv)
    if (cap is not None and day.get(it['ck'], 0) >= int(cap)) or sum(day.values()) >= int(cfg.get('max_posts_per_day_total', 8)):
        return 'hold', 'kuota harian penuh (dihitung konservatif)'
    sp_main = snap['data/social-posts.json']
    manual = AP.manual_guids(cfg, sp_main)
    meta = {x['id']: x.get('provider') for x in (snap['data/updates.json'].get('items') or []) if isinstance(x, dict) and x.get('id') and x.get('provider')}
    meta.update({'post:' + p_['id']: p_.get('provider') for p_ in (sp_main.get('items') or []) if isinstance(p_, dict) and p_.get('id') and p_.get('provider')})
    approvals = snap['data/social-approvals.json']['approved']
    pol = dict(wp, enabled=True)
    item = dict(it['item'], pub=cur[0]['pub'])
    for sn in (sent, sent_main):  # kebijakan harus lolos terhadap pembukuan lokal DAN main
        ok_, why_ = AP.gate(item, sn, NOW, pol, wl, manual, meta, AP.reserved_dates(manual, sp_main, sn, NOW, int(cfg.get('max_age_days', 4))), approvals)
        if not ok_:
            return 'hold', 'kebijakan: ' + why_
    if not cta_ok(kind, sv, it['inp'], cfg):
        return 'hold', 'cta_tidak_persis'
    return None


def preflight(k, ob, cfg0, outbox, sent, AP, wl, manual, meta, sp_items):
    """cek ulang LENGKAP tepat sebelum SATU mutasi (AP-R4B-02): SATU revisi main terkini dipatok (config, kebijakan, kode,
    rencana, QA, feed, persetujuan, log render/lisensi, pembukuan), byte media di revisi itu = byte yang dilayani situs,
    lalu Buffer dibaca ulang (channel, fingerprint, antrean) dan main dipastikan belum bergerak. Bergerak = ulang (maks 3x).
    -> ('ok'|'reconciled'|'hold'|'stop', alasan, waktu). stop = hentikan run; hold = lewati item ini saja."""
    it = ob['plan']; kind, sv, guid = it['kind'], it['sv'], it['item']['guid']
    if sha_obj(it) != ob.get('plan_sha'):
        return 'stop', 'rencana berubah dari yang tercatat', None
    if production_identity_errors():
        return 'stop', 'identitas/gerbang produksi', None
    running = running_code_sha(AP)
    for _ in range(3):
        try:
            fetch_main()
            rev = main_rev()
            snap = main_snapshot(rev, kind)
        except Exception as e:
            return 'stop', 'keadaan main tidak terbaca: ' + type(e).__name__, None
        try:
            bad = check_main(k, ob, it, snap, running, sent, outbox, AP, wl)
        except Exception as e:
            return 'stop', 'data main tidak sah: ' + type(e).__name__, None
        if bad:
            return bad[0], bad[1], None
        cfg = snap['data/social-autopost.json']
        # media: byte di revisi main == byte yang benar-benar dilayani situs (diunduh & di-hash), SEMUA aset
        ms = media_shas(it['inp'], lambda u: main_media_sha(u, rev))
        if not ms or media_shas(it['inp'], live_sha) != ms:
            return 'hold', 'media di situs berbeda dari yang diperiksa / tidak terverifikasi', None
        log_items = snap['data/social-log.json']['items']
        rv = (snap['data/social-review.json'].get('items') or {}).get(guid)
        ra = next((r.get('rendered_at') for r in reversed(log_items) if isinstance(r, dict) and r.get('key') == guid), None)
        qi = qa_issue(rv, ra, guid, kind, sv, it['item']['title'], it['item']['link'], it['inp'], ms,
                      license_of(guid, log_items, snap['data/social-photos.json']['items']), cfg.get('qa_max_age_hours', 72))
        if qi:
            return 'hold', qi, None
        # Buffer dibaca ulang SESUDAH semua pemeriksaan lambat (unduh media): fingerprint segar tepat sebelum mutasi
        try:
            orgs, chans = get_channels(cfg)
            fps, ids = upstream_fingerprints(orgs)
            queued = queued_counts(orgs)
        except Exception as e:
            return 'stop', 'Buffer tidak terbaca: ' + redact(e)[:120], None
        ch = next((c for c in chans if c['id'] == it.get('channel_id')), None)
        if not ch or it['inp'].get('channelId') != it.get('channel_id') or svc(ch['service']) != sv:
            return 'hold', 'channel tidak lagi memenuhi syarat', None
        if ob.get('fp') and ob['fp'] in fps:
            return 'reconciled', 'sudah ada di Buffer', fps[ob['fp']]
        if ob.get('post_id') and ob['post_id'] in ids:
            return 'reconciled', 'post id sudah ada di Buffer', ids[ob['post_id']]
        if it['inp'].get('mode') != 'shareNow' and kind != 'story' and queued.get(ch['id'], 0) >= int(cfg.get('max_queue_per_channel', 2)):
            return 'hold', 'antrean channel penuh', None
        # main tidak boleh bergerak selama pemeriksaan; bergerak = periksa ulang dengan revisi terbaru
        try:
            fetch_main()
            rev2 = main_rev()
        except Exception as e:
            return 'stop', 'keadaan main tidak terbaca: ' + type(e).__name__, None
        if rev2 != rev:
            print('main bergerak selama pemeriksaan (', rev[:8], '->', rev2[:8], '): periksa ulang')
            continue
        ok, why_c = remote_cfg_ok()  # pembacaan terakhir lewat API, sedekat mungkin dengan mutasi
        if not ok:
            return 'stop', 'gerbang konfigurasi main: ' + why_c, None
        return 'ok', '', None
    return 'stop', 'main terus bergerak selama pemeriksaan (3x)', None


def prune_sent(sent):
    sent['sent'] = list(dict.fromkeys(sent.get('sent', [])))[-6000:]  # urutan masuk dijaga: yang dibuang hanya yang tertua
    keep = (NOW.date() - datetime.timedelta(days=7)).isoformat()
    for f_ in ('daily_other', 'daily_prefix', 'daily'):
        sent[f_] = {d: v for d, v in sent.get(f_, {}).items() if d >= keep}


def stamp_cli(guid):
    """QA: ikat putusan LOLOS yang sudah ditulis ke isi persis saat ini (tanpa jaringan, tanpa token)"""
    try:
        cfg = json.load(open(CFG_P, encoding='utf-8')); reviews = json.load(open(REVIEW_P, encoding='utf-8'))
        log_items = json.load(open(os.path.join(ROOT, 'data', 'social-log.json'), encoding='utf-8'))['items']
    except Exception as e:
        print('GAGAL: data tidak terbaca', type(e).__name__); return 3
    photos = (load(os.path.join(ROOT, 'data', 'social-photos.json'), {}) or {}).get('items', [])
    ra = next((r.get('rendered_at') for r in reversed(log_items) if isinstance(r, dict) and r.get('key') == guid), None)
    err = stamp(guid, reviews.get('items', {}).get(guid) or {}, cfg, ra, log_items, photos)
    if err:
        print('GAGAL stempel QA:', err); return 1
    save_json(REVIEW_P, reviews, 1)
    print('stempel QA:', guid, sorted(reviews['items'][guid]['approved'])); return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    phase = argv[0] if argv else 'plan'
    if phase == 'stamp' and len(argv) == 2:
        return stamp_cli(argv[1])
    if phase not in ('plan', 'send'):
        print('pemakaian: post_to_buffer.py plan | send | stamp <guid>'); return 64
    cfg, DRY, why = common(phase)
    if cfg is None:
        print('TIDAK ADA KIRIMAN (konfigurasi):', why)
        return 0 if 'emergency_pause' in why or 'enabled' in why else 3
    if not KEY:
        print('BUFFER_API_KEY not set: autopost skipped.'); return 0
    if DRY:
        print('DRY RUN (tidak ada createPost):', why)
    sys.path.insert(0, os.path.join(ROOT, 'scripts'))
    import autopost_policy as AP
    pol = dict(cfg.get('weekly_policy') or {}); pol['enabled'] = True  # pemilihan selalu memakai gerbang kebijakan
    wl = AP.load_whitelist()
    approvals = (load(os.path.join(ROOT, 'data', 'social-approvals.json'), {}) or {}).get('approved', {})
    sp_items = load(os.path.join(ROOT, 'data', 'social-posts.json'), {})
    manual = AP.manual_guids(cfg, sp_items)
    meta = {x['id']: x.get('provider') for x in load(os.path.join(ROOT, 'data', 'updates.json'), {}).get('items', []) if x.get('provider')}
    meta.update({'post:' + p_['id']: p_.get('provider') for p_ in sp_items.get('items', []) if p_.get('id') and p_.get('provider')})
    rid = run_id()
    try:
        outbox = load_outbox()
        orgs, chans = get_channels(cfg)
        up_fps, up_ids = upstream_fingerprints(orgs)
    except FailClosed as e:
        print('FAIL-CLOSED:', e); return 3
    except Exception as e:
        print('FAIL-CLOSED (lookup Buffer):', redact(e)[:200]); return 3
    print('channels:', [(svc(c['service']), c.get('displayName') or c.get('name')) for c in chans])
    if phase == 'plan':
        sent = load(SENT_P, {"note": "Postingan yang sudah dikirim ke Buffer (guid|kind|channel).", "sent": []})
        stat = reconcile(outbox, up_fps, up_ids, rid)
        print('rekonsiliasi:', stat, '; dibukukan:', rebook(outbox, sent, AP, pol, wl, meta))
        try:
            queued = queued_counts(orgs)
        except FailClosed as e:
            print('FAIL-CLOSED:', e); return 3
        reserved = AP.reserved_dates(manual, sp_items, sent, NOW, int(cfg.get('max_age_days', 4)))
        skipped, audited, errors, waiting = {}, set(), [], set()
        reviews = load(REVIEW_P, {"note": "Hasil cek otomatis ChatGPT (OpenAI) per postingan sebelum tayang.", "items": {}})
        plan = select(cfg, pol, AP, wl, approvals, manual, meta, reserved, sent, chans, queued, up_fps, outbox, skipped, audited, errors, waiting, reviews)
        print(f'rencana: {len(plan)} kiriman; ditahan {skipped}; menunggu QA {len(waiting)}; karantina {stat["quarantined"]}')
        if stat['quarantined']:
            print('ALERT: ada kiriman terkarantina (status Buffer tidak pasti) - cek manual, lepas lewat data/buffer-outbox-release.json')
        if DRY:
            for it in plan:
                print('DRY RUN akan kirim:', it['kind'], it['sv'], it['item']['guid'])
            return 0
        for it in plan:
            old = outbox['items'].get(it['key'])
            if old:
                set_status(dict(old), 'planned')  # hanya released/not_sent/failed yang boleh direncanakan ulang
                outbox.setdefault('history', []).append({x: old.get(x) for x in ('attempt', 'status', 'at', 'reason', 'release_id') if old.get(x)} | {"key": it['key']})
            it = json.loads(json.dumps(it, default=str))  # bentuk persis seperti tersimpan
            outbox['items'][it['key']] = {"status": "planned", "run": rid, "attempt": rid + ':' + sha_obj(it['key'])[:8], "at": NOW.isoformat(),
                                          "fp": it['fp'], "plan_sha": sha_obj(it), "plan": it}
        outbox['history'] = outbox.get('history', [])[-500:]
        cut = (NOW - datetime.timedelta(days=30)).isoformat()
        outbox['items'] = {k: v for k, v in outbox['items'].items() if v.get('status') in ('planned', 'pending', 'quarantined') or str(v.get('at', '')) >= cut}
        save_json(OUTBOX_P, outbox, 1)
        save_json(REVIEW_P, reviews, 1)
        prune_sent(sent)
        sent['waiting_review'] = sorted(waiting); sent['policy_skipped'] = skipped; sent['last_plan'] = NOW.isoformat()
        save_json(SENT_P, sent)
        return 2 if stat['quarantined'] else 0
    # ---- send ----
    if DRY:
        print('DRY RUN: fase kirim dilewati.'); return 0
    if not git_plan_committed():
        print('FAIL-CLOSED: rencana outbox belum tersimpan di origin/main.'); return 3
    sent = load(SENT_P, {"note": "Postingan yang sudah dikirim ke Buffer (guid|kind|channel).", "sent": []})
    mine = [(k, v) for k, v in outbox['items'].items() if v.get('status') == 'planned' and v.get('run') == rid]
    cnt = {'sent': 0, 'reconciled': 0, 'ambiguous': 0, 'failed': 0, 'not_sent': 0}
    stop = None
    for k, ob in mine:
        it = ob['plan']
        if stop:
            set_status(ob, 'not_sent', reason=stop); cnt['not_sent'] += 1; continue
        act, why_p, when = preflight(k, ob, cfg, outbox, sent, AP, wl, manual, meta, sp_items)
        if act in ('stop', 'hold'):
            set_status(ob, 'not_sent', reason=why_p); cnt['not_sent'] += 1
            print('TIDAK DIKIRIM ->', k, ':', why_p)
            if act == 'stop':
                stop = why_p
            continue
        if act == 'reconciled':
            set_status(ob, 'sent', reconciled_at=NOW.isoformat(), accepted_at=when.isoformat()); cnt['reconciled'] += 1
            save_json(OUTBOX_P, outbox, 1); rebook(outbox, sent, AP, pol, wl, meta); save_json(SENT_P, sent); save_json(OUTBOX_P, outbox, 1); continue
        set_status(ob, 'pending', sent_at=NOW.isoformat()); save_json(OUTBOX_P, outbox, 1)
        try:
            # TEPAT SATU createPost per upaya. Tidak ada jalur cadangan antrean. Hanya penolakan bertipe terbukti = failed (boleh direncanakan ulang)
            pid = create_post(dict(it['inp']))
            set_status(ob, 'sent', post_id=pid, accepted_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
            save_json(OUTBOX_P, outbox, 1)
            rebook(outbox, sent, AP, pol, wl, meta); cnt['sent'] += 1
            print('sent', it['kind'], it['sv'], it['item']['guid'])
        except Ambiguous as e:
            ob['error'] = redact(e)[:160]; cnt['ambiguous'] += 1  # tetap pending -> dikarantina run berikutnya
            stop = 'respons ambigu'
            print('AMBIGU: berhenti, tanpa retry ->', k)
        except RuntimeError as e:
            set_status(ob, 'failed', error=redact(e)[:160]); cnt['failed'] += 1
            print('DITOLAK Buffer ->', k, ob['error'])
        save_json(SENT_P, sent); save_json(OUTBOX_P, outbox, 1)
    prune_sent(sent)
    AP.prune(sent, NOW)
    sent['last_run'] = NOW.isoformat(); sent['last_counts'] = cnt
    save_json(OUTBOX_P, outbox, 1); save_json(SENT_P, sent)
    print('HASIL KIRIM:', json.dumps(cnt))
    return 2 if (cnt['ambiguous'] or cnt['failed']) else 0


if __name__ == '__main__':
    sys.exit(main())
