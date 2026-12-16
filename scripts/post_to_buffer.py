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
GUARD_VERSION = 4  # AQ-040 r4: tanpa fallback mutasi kedua, validasi kelayakan + hash config/rencana per mutasi, QA segar + content_sha, rilis karantina sekali per percobaan, rekonsiliasi membukukan kuota
CTA_LINE = 'Download app Talented: pricelist.talentededucationgroup.com'
NOW = datetime.datetime.now(datetime.timezone.utc)
REPO = 'talentededucationgroup/teg-tutorial'
PROD_WORKFLOW_REF = REPO + '/.github/workflows/updates-feed.yml@refs/heads/main'
OWN_MEDIA = ('https://info.talentededucationgroup.com/', 'https://talentededucationgroup.github.io/teg-tutorial/')
RELEASE_P = os.path.join(ROOT, 'data', 'buffer-outbox-release.json')  # pemilik: kunci karantina yang sudah dicek manual tidak ada di Buffer
QA_SKEW = datetime.timedelta(minutes=5)


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False, default=str)


def sha(obj):
    return hashlib.sha256((obj if isinstance(obj, str) else canon(obj)).encode('utf-8')).hexdigest()


def cfg_sha(cfg):
    """hash config kanonik (AP-R3-02): rencana hanya boleh dikirim bila config main saat kirim identik"""
    return sha(canon(cfg)) if isinstance(cfg, dict) else None


def qa_content_sha(text, media):
    """AP-R3-03: sidik isi yang di-QA = caption dinormalisasi (spasi) + '|' + URL media. Ditulis QA, dicek sebelum kirim."""
    return hashlib.sha256((re.sub(r'\s+', ' ', str(text or '')).strip() + '|' + str(media or '')).encode('utf-8')).hexdigest()


def parse_ts(v):
    """ISO-8601 ber-zona waktu -> datetime UTC; selain itu None"""
    try:
        d = datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except Exception:
        return None
    return d.astimezone(datetime.timezone.utc) if d.tzinfo else None


def qa_problem(rv, text, media, cfg):
    """None bila verdict QA SEGAR dan untuk isi PERSIS ini; selain itu alasan (= tunggu QA, tidak dikirim)"""
    if not isinstance(rv, dict):
        return 'tanpa QA'
    ca = parse_ts(rv.get('checked_at'))
    if ca is None:
        return 'checked_at QA tidak valid'
    if ca > NOW + QA_SKEW:
        return 'checked_at QA di masa depan'
    try:
        max_h = float(cfg.get('qa_max_age_hours', 72))
    except Exception:
        return 'qa_max_age_hours tidak valid'
    if ca < NOW - datetime.timedelta(hours=max_h):
        return 'QA kedaluwarsa (> %g jam)' % max_h
    cs = rv.get('content_sha')
    if not cs:
        return 'QA tanpa content_sha'
    if cs != qa_content_sha(text, media):
        return 'isi/media berubah setelah QA'
    return None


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
    """kirim hanya dari job produksi yang sah + gerbang terpisah (variabel repo AUTOPOST_SEND_GATE=open, di luar kode)"""
    e = os.environ
    errs = []
    if e.get('GITHUB_ACTIONS') != 'true': errs.append('bukan GitHub Actions')
    if e.get('GITHUB_REPOSITORY') != REPO: errs.append('repo bukan ' + REPO)
    if e.get('GITHUB_REF') != 'refs/heads/main': errs.append('ref bukan main')
    if e.get('GITHUB_WORKFLOW_REF') != PROD_WORKFLOW_REF: errs.append('workflow bukan updates-feed.yml@main')
    if e.get('AUTOPOST_SEND_GATE') != 'open': errs.append('AUTOPOST_SEND_GATE tidak open')
    if e.get('AUTOPOST_DRY_RUN'): errs.append('AUTOPOST_DRY_RUN')
    return errs


def remote_cfg_ok():
    """cek ulang konfigurasi TERKINI di main (bukan salinan checkout) sebelum SETIAP mutasi; gagal = tidak kirim.
    Mengembalikan (ok, alasan, cfg_main) - cfg_main dipakai fase kirim untuk membandingkan hash dengan rencana."""
    tok = os.environ.get('GITHUB_TOKEN', '').strip()
    if not tok:
        return False, 'GITHUB_TOKEN tidak ada', None
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/contents/data/social-autopost.json?ref=main',
                                 headers={'Accept': 'application/vnd.github.raw+json', 'Authorization': 'Bearer ' + tok,
                                          'Cache-Control': 'no-cache'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            cfg = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        return False, 'konfigurasi main tidak terbaca: ' + type(e).__name__, None
    err = strict_cfg_obj(cfg)
    return (err is None), (err or 'ok'), (cfg if err is None else None)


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
    """fingerprint semua post Buffer (semua status) yang dibuat <= days terakhir. Urut createdAt desc; berhenti bila
    melewati batas tanggal. Paginasi rusak/berulang/melebihi batas/format aneh -> FailClosed (tidak pernah set parsial)."""
    since = NOW - datetime.timedelta(days=days)
    q = """query P($o:OrganizationId!,$a:String){ posts(input:{organizationId:$o, filter:{status:[draft,needs_approval,scheduled,sending,sent,error]}, sort:[{field: createdAt, direction: desc}]}, first:100, after:$a){
      edges{ node{ id channelId text createdAt } } pageInfo{ hasNextPage endCursor } } }"""
    fps, ids = set(), set()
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
                    ids.add(n['id'])
                    f = fingerprint(n['channelId'], n.get('text'))
                    if f:
                        fps.add(f)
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
        if e.code >= 500:
            raise Ambiguous(f'HTTP {e.code}')  # server error: status kiriman tidak pasti
        raise RuntimeError(f'HTTP {e.code}')  # 4xx: pasti ditolak
    except Exception as e:  # timeout, koneksi putus, JSON rusak
        raise Ambiguous(redact(e)[:200])
    if out.get('errors'):
        if out.get('data') and any(v for v in (out.get('data') or {}).values()):
            raise Ambiguous('sukses parsial GraphQL: ' + redact(json.dumps(out['errors']))[:200])
        raise RuntimeError(redact(json.dumps(out['errors']))[:400])
    if not isinstance(out.get('data'), dict):
        raise Ambiguous('respons tanpa data')
    return out['data']


def feed(name):
    try:
        root = ET.parse(os.path.join(ROOT, name)).getroot()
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


def x_text(i):
    """X/Threads: judul + link + baris CTA baku persis (AQ-040); judul dipotong agar total <= 280"""
    tail = f" {i['link']}\n{CTA_LINE}"
    t = re.sub(r'^[^\w]+', '', i['title'])[:max(20, 280 - len(tail))]
    return (t + tail)[-280:] if len(t + tail) > 280 else t + tail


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
            text = text[:1490].rsplit('\n', 1)[0].rstrip()  # Google Business summary max 1500 chars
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
            return dict(base, text=i['text'][:2000], assets=a)
        if s == 'youtube':
            return dict(base, text=i['text'][:4900], assets=a,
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
    v['content_sha'] = qa_content_sha(i['text'], i['media'])  # AP-R3-03: verdict terikat ke isi persis yang dicek
    return v


MUT = """mutation P($input: CreatePostInput!) { createPost(input: $input) {
  ... on PostActionSuccess { post { id } }
  ... on MutationError { message } } }"""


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
               "(pemilik melepas SATU percobaan lewat data/buffer-outbox-release.json: {releases:[{key, attempt_at (= 'at' item), "
               "reason, released_at}]}; sekali pakai, dicatat di released_attempts); sent/not_sent/failed/released = final per percobaan. "
               "booked = kuota sudah dibukukan (sekali).")
BLOCKING = ('planned', 'pending', 'quarantined', 'sent')
# AP-R3-05: transisi status monoton. sent tidak pernah mundur. Status final hanya diganti oleh percobaan BARU (planned).
TRANSITIONS = {
    None: {'planned'},
    'planned': {'pending', 'sent', 'not_sent', 'quarantined', 'released'},
    'pending': {'sent', 'failed', 'quarantined', 'released'},
    'quarantined': {'sent', 'released'},
    'sent': set(),
    'failed': {'planned'}, 'not_sent': {'planned'}, 'released': {'planned'},
}


def transition(ob, new, **kw):
    """ubah status hanya bila transisi sah; mengembalikan True/False (status tidak berubah bila ditolak)"""
    cur = ob.get('status')
    if new not in TRANSITIONS.get(cur, set()):
        print('TRANSISI DITOLAK:', cur, '->', new)
        return False
    ob['status'] = new
    ob.update(kw)
    return True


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


def load_releases():
    """rilis karantina pemilik: hanya objek lengkap {key, attempt_at, reason, released_at}. Format lama (released_keys) diabaikan."""
    rel = (load(RELEASE_P, {}) or {})
    out = []
    for r in (rel.get('releases') if isinstance(rel, dict) else None) or []:
        if not isinstance(r, dict):
            continue
        if not all(isinstance(r.get(f), str) and r.get(f).strip() for f in ('key', 'attempt_at', 'reason', 'released_at')):
            continue
        ra, aa = parse_ts(r['released_at']), parse_ts(r['attempt_at'])
        if ra is None or aa is None or ra < aa or ra > NOW + QA_SKEW:
            continue  # rilis harus sesudah percobaan itu & tidak di masa depan
        out.append(r)
    return out


def book_once(ob, sent, book):
    """AP-R3-05: kuota dibukukan TEPAT sekali per percobaan yang terbukti terkirim (flag booked di item outbox)"""
    # hanya item skema v4 (punya plan_sha); item lama tanpa flag tidak dibukukan ulang (hindari hitung ganda)
    if ob.get('status') == 'sent' and not ob.get('booked') and ob.get('plan_sha') and isinstance(ob.get('plan'), dict):
        when = parse_ts(ob.get('sent_at')) or parse_ts(ob.get('at')) or NOW
        book(ob['plan'], when)
        ob['booked'] = True
        return True
    return False


def reconcile(outbox, up_fps, up_ids, rid, book=None, sent=None):
    """status belum final dari run LAIN -> sent bila terbukti ada di Buffer (+ kuota dibukukan sekali); rilis pemilik yang
    cocok PERSIS dengan percobaan ini (attempt_at == at, belum dipakai) -> released; selain itu quarantined."""
    rels = load_releases()
    stat = {'sent': 0, 'quarantined': 0, 'released': 0, 'booked': 0}
    for k, ob in outbox['items'].items():
        st = ob.get('status')
        if st in ('planned', 'pending', 'quarantined') and ob.get('run') != rid:
            if (ob.get('post_id') and ob['post_id'] in up_ids) or (ob.get('fp') and ob['fp'] in up_fps):
                transition(ob, 'sent', reconciled_at=NOW.isoformat()); stat['sent'] += 1
            else:
                at = str(ob.get('at') or '')
                used = set(ob.get('released_attempts') or [])
                r = next((r for r in rels if r['key'] == k and r['attempt_at'] == at and at and at not in used), None)
                if r:
                    transition(ob, 'released', reconciled_at=NOW.isoformat(), release_reason=r['reason'][:200],
                               released_at=r['released_at'], released_attempt=at,
                               released_attempts=sorted(used | {at}))
                    stat['released'] += 1
                else:
                    if st != 'quarantined':
                        transition(ob, 'quarantined', quarantined_at=NOW.isoformat())
                    stat['quarantined'] += 1
        if book is not None and book_once(ob, sent, book):
            stat['booked'] += 1
    return stat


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
    rendered = {r['key']: r.get('rendered_at') for r in load(os.path.join(ROOT, 'data', 'social-log.json'), {}).get('items', []) if isinstance(r, dict) and r.get('rendered_at')}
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
            i['story_video'] = alt if alt in ready else None
        # QA WAJIB untuk SETIAP kiriman otomatis (termasuk instant): verdict LOLOS yang SEGAR (checked_at valid, tidak di masa
        # depan, <= qa_max_age_hours), lebih baru dari render terakhir, dan content_sha = isi + media PERSIS item ini (AP-R3-03)
        rv = reviews['items'].get(i['guid'])
        ra = parse_ts(rendered.get(i['guid']))
        if rv:
            why_qa = qa_problem(rv, i['text'], i['media'], cfg)
            if not why_qa and ra and parse_ts(rv.get('checked_at')) < ra:
                why_qa = 'kartu dibuat ulang setelah dicek'
            if why_qa:
                print('QA tidak berlaku (' + why_qa + '):', i['guid'])
                rv = None
        if not rv and kind == 'feed' and OAI:
            try:
                rv = review(i, cfg); reviews['items'][i['guid']] = rv
                print('review', i['guid'], rv['verdict'], '; '.join(rv.get('reasons', []))[:200])
            except Exception as e:
                errors.append(f"review/{i['guid']}: {redact(e)[:160]}"); continue
        if rv and qa_problem(rv, i['text'], i['media'], cfg):
            rv = None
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
            fp = fingerprint(ch['id'], inp.get('text'))
            if fp and (fp in up_fps or fp in blocked_fps or fp in planned_fps):
                print('lewati: konten identik sudah ada/terkarantina/direncanakan di channel ini ->', k)
                continue
            item_rec = {x: (i[x].isoformat() if x == 'pub' else i[x]) for x in i if x in ('guid', 'title', 'link', 'text', 'media', 'pub', 'program', 'topic', 'angle', 'image_hash', 'content_category')}
            plan.append({"key": k, "fp": fp, "inp": inp, "kind": kind, "sv": sv, "ck": ck, "pfx": pfx, "wpfx": wpfx,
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
    """rencana harus sudah tersimpan di origin/main (tahan crash/runner baru) sebelum mutasi apa pun, DAN skrip + kebijakan +
    config yang berjalan harus identik dengan origin/main (AP-R3-04: rollback/salinan lain tidak boleh mengirim)"""
    import subprocess
    try:
        subprocess.run(['git', 'fetch', '-q', 'origin', 'main'], cwd=ROOT, check=True, timeout=60)
        r = subprocess.run(['git', 'diff', '--quiet', 'origin/main', '--'] + list(IMMUTABLE_AT_SEND), cwd=ROOT, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def apply_book(sent, AP, pol, wl, meta, it, sv_, when=None):
    """pembukuan kuota/riwayat HANYA setelah kiriman terbukti diterima (dipanggil lewat book_once: sekali per percobaan)"""
    when = when or NOW
    today = when.date().isoformat()
    i = dict(it['item']); guid = i['guid']
    sent.setdefault('sent', [])
    if it['key'] not in sent['sent']:
        sent['sent'].append(it['key'])
    AP.record(sent, i, when, manual=it['manual'], cat=AP.content_category(i, dict(AP.DEFAULT, **pol), wl, AP.wib_date(when), meta), meta=meta)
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
        wk = '%d-W%02d' % when.isocalendar()[:2]
        lst = sent.setdefault('weekly_prefix', {}).setdefault(wk, {}).setdefault(it['wpfx'], [])
        if guid not in lst: lst.append(guid)


def send_ineligible(it, rcfg, orgs, sent, reviews, sent_this_run):
    """AP-R3-02/03: validasi ulang TEPAT sebelum mutasi memakai config main terkini + data Buffer terkini.
    None = boleh kirim; selain itu alasan (awalan FAIL-CLOSED = hentikan seluruh fase kirim)."""
    try:
        _o, chans_now = get_channels(rcfg)
        queued_now = queued_counts(orgs)
    except Exception as e:
        return 'FAIL-CLOSED: channel/antrean Buffer tidak terbaca: ' + redact(e)[:120]
    inp, kind, item = it.get('inp') or {}, it.get('kind'), it.get('item') or {}
    guid = item.get('guid') or ''
    ch = next((c for c in chans_now if c.get('id') == inp.get('channelId')), None)
    if not ch:
        return 'channel tidak lagi diizinkan/aktif (allowlist, pause antrean, atau layanan)'
    if svc(ch.get('service')) != it.get('sv'):
        return 'layanan channel berubah'
    if guid in set(rcfg.get('do_not_post') or []):
        return 'do_not_post'
    if sent_this_run >= int(rcfg.get('max_per_run', 6)):
        return 'max_per_run'
    today = NOW.date().isoformat()
    day = (sent.get('daily') or {}).get(today, {})
    if sum(day.values()) >= int(rcfg.get('max_posts_per_day_total', 8)):
        return 'batas harian total'
    cap = (rcfg.get('daily_caps_by_kind', {}).get(kind) or {}).get(it.get('sv'))
    if cap is not None and day.get(it.get('ck'), 0) >= int(cap):
        return 'batas harian per channel/jenis'
    if rcfg.get('post_mode') != 'now' and kind != 'story' and queued_now.get(ch['id'], 0) >= int(rcfg.get('max_queue_per_channel', 2)):
        return 'antrean channel penuh'
    pfx, wpfx = it.get('pfx'), it.get('wpfx')
    if pfx:
        lst = ((sent.get('daily_prefix') or {}).get(today) or {}).get(pfx, [])
        if guid not in lst and len(lst) >= int((rcfg.get('max_items_per_day_by_prefix') or {}).get(pfx, 0)):
            return 'batas harian prefix'
    if wpfx:
        wk = '%d-W%02d' % NOW.isocalendar()[:2]
        lst = ((sent.get('weekly_prefix') or {}).get(wk) or {}).get(wpfx, [])
        if guid not in lst and len(lst) >= int((rcfg.get('max_items_per_week_by_prefix') or {}).get(wpfx, 0)):
            return 'batas mingguan prefix'
    if it.get('other'):
        lst = (sent.get('daily_other') or {}).get(today, [])
        if guid not in lst and len(lst) >= int((rcfg.get('country_focus') or {}).get('other_max_per_day', 1)):
            return 'batas harian negara lain'
    rv = (reviews.get('items') or {}).get(guid)
    why_qa = qa_problem(rv, item.get('text'), item.get('media'), rcfg)
    if why_qa:
        return 'QA: ' + why_qa
    if rv.get('verdict') != 'LOLOS':
        return 'QA bukan LOLOS'
    return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    phase = argv[0] if argv else 'plan'
    if phase not in ('plan', 'send'):
        print('pemakaian: post_to_buffer.py plan|send'); return 64
    cfg, DRY, why = common(phase)
    if cfg is None:
        print('TIDAK ADA KIRIMAN (konfigurasi):', why)
        return 0 if 'emergency_pause' in why or 'enabled' in why else 3
    if not KEY:
        print('BUFFER_API_KEY not set: autopost skipped.'); return 0
    plan_cfg_sha = cfg_sha(cfg)  # hash config file APA ADANYA, sebelum dimodifikasi pemilihan (AP-R3-02)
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
    def book(it, when=None):
        apply_book(sent, AP, pol, wl, meta, it, it['sv'], when)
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
        stat = reconcile(outbox, up_fps, up_ids, rid, book, sent)  # kuota kiriman terekonsiliasi dihitung SEBELUM rencana baru
        print('rekonsiliasi:', stat)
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
            prev = outbox['items'].get(it['key']) or {}
            if prev.get('status') not in (None, 'failed', 'not_sent', 'released'):
                continue  # monoton: percobaan aktif/terkirim tidak pernah ditimpa
            plan_json = json.loads(canon(it))  # bentuk tersimpan = bentuk yang di-hash
            outbox['items'][it['key']] = {"status": "planned", "run": rid, "at": NOW.isoformat(), "fp": it['fp'],
                                          "cfg_sha": plan_cfg_sha, "plan_sha": sha(plan_json), "plan": plan_json,
                                          "released_attempts": list(prev.get('released_attempts') or [])}
        cut = (NOW - datetime.timedelta(days=30)).isoformat()
        outbox['items'] = {k: v for k, v in outbox['items'].items() if v.get('status') in ('planned', 'pending', 'quarantined') or str(v.get('at', '')) >= cut}
        sent['waiting_review'] = sorted(waiting); sent['policy_skipped'] = skipped; sent['last_plan'] = NOW.isoformat()
        save_json(SENT_P, sent)  # kuota dulu: crash di antara dua tulisan = hitung ganda (konservatif), bukan hilang
        save_json(OUTBOX_P, outbox, 1)
        save_json(REVIEW_P, reviews, 1)
        return 2 if stat['quarantined'] else 0
    # ---- send ----
    if DRY:
        print('DRY RUN: fase kirim dilewati.'); return 0
    if not git_plan_committed():
        print('FAIL-CLOSED: rencana outbox / skrip / kebijakan / config belum identik dengan origin/main.'); return 3
    sent = load(SENT_P, {"note": "Postingan yang sudah dikirim ke Buffer (guid|kind|channel).", "sent": []})
    reviews = load(REVIEW_P, {"items": {}})
    mine = [(k, v) for k, v in outbox['items'].items() if v.get('status') == 'planned' and v.get('run') == rid]
    cnt = {'sent': 0, 'reconciled': 0, 'ambiguous': 0, 'failed': 0, 'not_sent': 0}
    stop = None
    for k, ob in mine:
        it = ob.get('plan') or {}
        if stop:
            transition(ob, 'not_sent', reason=stop); cnt['not_sent'] += 1; continue
        # (1) config main TERKINI: enabled/pause DAN identik (hash) dengan config saat rencana dibuat
        ok, why_c, rcfg = remote_cfg_ok()
        if not ok:
            stop = 'gerbang konfigurasi main: ' + why_c
        elif not ob.get('cfg_sha') or cfg_sha(rcfg) != ob['cfg_sha'] or plan_cfg_sha != ob['cfg_sha']:
            stop = 'konfigurasi main berubah sejak rencana dibuat'
        if stop:
            transition(ob, 'not_sent', reason=stop); cnt['not_sent'] += 1; continue
        # (2) isi rencana tidak berubah sejak di-commit
        if not ob.get('plan_sha') or sha(it) != ob['plan_sha']:
            transition(ob, 'not_sent', reason='isi rencana berubah/rusak'); cnt['not_sent'] += 1; continue
        if ob.get('fp') and ob['fp'] in up_fps:
            transition(ob, 'sent', reconciled_at=NOW.isoformat()); cnt['reconciled'] += 1
            book_once(ob, sent, book); save_json(SENT_P, sent); save_json(OUTBOX_P, outbox, 1); continue
        # (3) kelayakan TERKINI tepat sebelum mutasi (AP-R3-02)
        why_n = send_ineligible(it, rcfg, orgs, sent, reviews, cnt['sent'])
        if why_n:
            if why_n.startswith('FAIL-CLOSED'):
                stop = why_n
            transition(ob, 'not_sent', reason=why_n); cnt['not_sent'] += 1
            print('TIDAK DIKIRIM ->', k, why_n); continue
        transition(ob, 'pending', sent_at=NOW.isoformat()); save_json(OUTBOX_P, outbox, 1)
        try:
            # AP-R3-01: SATU mutasi per item. Pesan error = penolakan pasti -> failed. TIDAK ada fallback/mutasi kedua.
            r = gql(MUT, {"input": dict(it['inp'])})['createPost']
            if not isinstance(r, dict):
                raise Ambiguous('respons createPost tidak dikenal')
            pid = (r.get('post') or {}).get('id')
            if r.get('message') and not pid:
                raise RuntimeError(r['message'])
            if not pid:
                raise Ambiguous('respons sukses tanpa post id')
            transition(ob, 'sent', post_id=pid); cnt['sent'] += 1
            up_fps.add(ob.get('fp')) if ob.get('fp') else None
            book_once(ob, sent, book)
            print('sent', it['kind'], it['sv'], it['item']['guid'])
        except Ambiguous as e:
            ob['error'] = redact(e)[:160]; cnt['ambiguous'] += 1  # tetap pending -> dikarantina run berikutnya
            stop = 'respons ambigu'
            print('AMBIGU: berhenti, tanpa retry ->', k)
        except Exception as e:
            transition(ob, 'failed')
            ob['error'] = redact(e)[:160]; cnt['failed'] += 1
            print('DITOLAK Buffer (final, tanpa kirim ulang) ->', k, ob['error'])
        save_json(SENT_P, sent); save_json(OUTBOX_P, outbox, 1)
    sent['sent'] = sorted(set(sent.get('sent', [])))[-3000:]
    keep = (NOW.date() - datetime.timedelta(days=7)).isoformat()
    for f_ in ('daily_other', 'daily_prefix', 'daily'):
        sent[f_] = {d: v for d, v in sent.get(f_, {}).items() if d >= keep}
    AP.prune(sent, NOW)
    sent['last_run'] = NOW.isoformat(); sent['last_counts'] = cnt
    save_json(OUTBOX_P, outbox, 1); save_json(SENT_P, sent)
    print('HASIL KIRIM:', json.dumps(cnt))
    return 2 if (cnt['ambiguous'] or cnt['failed']) else 0


if __name__ == '__main__':
    sys.exit(main())
