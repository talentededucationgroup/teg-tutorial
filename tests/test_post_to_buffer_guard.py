"""AQ-040 r2 - uji anti-dobel post_to_buffer.py tanpa jaringan. Jalankan: python3 tests/test_post_to_buffer_guard.py
Skenario: crash/timeout setelah createPost (respons ambigu), rekonsiliasi upstream, status lokal hilang,
upstream tidak terbaca (fail-closed), emergency pause, dry-run staging, CTA tidak persis, token redaction, 2 run beruntun."""
import datetime, importlib, json, os, shutil, sys, tempfile, types
HERE = os.path.dirname(os.path.abspath(__file__))
SCR = os.path.join(HERE, '..', 'scripts')
sys.path.insert(0, SCR)
R = []


def t(name, ok, info=''):
    R.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  ' + str(info)[:300]))


CTA = 'Download app Talented: pricelist.talentededucationgroup.com'
CH = {'id': '6aff3157ece6dfde5f2203ab', 'name': 'ig', 'displayName': 'IG', 'service': 'instagram', 'isQueuePaused': False}


class FakeBuffer:
    """meniru Buffer GraphQL: menyimpan post; opsi gagal ambigu setelah menyimpan, atau daftar post gagal dibaca"""
    def __init__(self, ambiguous_after_create=0, list_fails=False):
        self.posts, self.creates, self.amb, self.list_fails = [], 0, ambiguous_after_create, list_fails

    def __call__(self, q, v=None):
        PB = sys.modules['post_to_buffer']
        if 'organizations' in q:
            return {'account': {'organizations': [{'id': 'org1', 'name': 'o'}]}}
        if 'channels(' in q:
            return {'channels': [CH]}
        if 'posts(' in q:
            if self.list_fails:
                raise PB.Ambiguous('timeout')
            if 'scheduled]}' in q.replace(' ', '') and 'needs_approval' not in q:
                return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
            edges = [{'node': {'id': p['id'], 'channelId': p['channelId'], 'text': p['text'], 'createdAt': p['createdAt'],
                               'assets': [{'source': p['src']}]}} for p in self.posts]
            return {'posts': {'edges': edges, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
        if 'createPost' in q:
            inp = v['input']; self.creates += 1
            src = next((a.get('image', a.get('video', {})).get('url') for a in inp['assets']), None)
            self.posts.append({'id': 'p%d' % self.creates, 'channelId': inp['channelId'], 'text': inp.get('text', ''), 'src': src,
                               'createdAt': PB.NOW.isoformat().replace('+00:00', 'Z')})
            if self.amb:
                self.amb -= 1
                raise PB.Ambiguous('The read operation timed out')  # Buffer sudah menyimpan, respons hilang
            return {'createPost': {'post': {'id': 'p%d' % self.creates}}}
        raise AssertionError('query tak terduga: ' + q[:80])


def setup(caption, cfg_extra=None, key='bufkey_SECRET_1234567890'):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, 'data')); os.makedirs(os.path.join(d, 'scripts'))
    shutil.copy(os.path.join(SCR, 'autopost_policy.py'), os.path.join(d, 'scripts'))
    cfg = {'enabled': True, 'emergency_pause': False, 'mode': 'queue', 'max_per_run': 5, 'max_age_days': 4,
           'max_queue_per_channel': 9, 'stories': False, 'reels': False}
    cfg.update(cfg_extra or {})
    json.dump(cfg, open(os.path.join(d, 'data', 'social-autopost.json'), 'w'))
    os.environ['BUFFER_API_KEY'] = key
    os.environ.pop('GITHUB_REF_NAME', None); os.environ.pop('AUTOPOST_DRY_RUN', None)
    PB = importlib.reload(importlib.import_module('post_to_buffer'))
    PB.ROOT = d
    PB.CFG_P = os.path.join(d, 'data', 'social-autopost.json'); PB.SENT_P = os.path.join(d, 'data', 'buffer-sent.json')
    PB.OUTBOX_P = os.path.join(d, 'data', 'buffer-outbox.json'); PB.REVIEW_P = os.path.join(d, 'data', 'social-review.json')
    item = {'guid': 'program:uji-1', 'title': 'Uji', 'link': 'https://info.talentededucationgroup.com/x',
            'text': caption, 'media': 'https://info.talentededucationgroup.com/social/cards/uji.png', 'pub': PB.NOW - datetime.timedelta(hours=1)}
    PB.feed = lambda name: [dict(item)] if name == 'social-feed.xml' else []

    class Head:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    PB.urllib.request.urlopen = lambda *a, **k: Head()
    return PB, d


def outbox(d):
    try:
        return json.load(open(os.path.join(d, 'data', 'buffer-outbox.json')))['items']
    except Exception:
        return {}


CAP = 'Info program uji.\n\n' + CTA + '\nTalented Education Group'

# 1. normal: 1 kali kirim, run kedua tidak mengirim lagi
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.main(); PB.main()
t('normal: 2 run beruntun = 1 createPost', fb.creates == 1, fb.creates)
t('normal: outbox status sent + post id', list(outbox(d).values())[0].get('status') == 'sent' and list(outbox(d).values())[0].get('post_id') == 'p1', outbox(d))

# 2. respons ambigu setelah createPost -> run berikut rekonsiliasi, TIDAK kirim ulang
PB, d = setup(CAP); fb = FakeBuffer(ambiguous_after_create=1); PB.gql = fb; PB.main()
t('ambigu: outbox tetap pending, 1 createPost', fb.creates == 1 and list(outbox(d).values())[0]['status'] == 'pending', (fb.creates, outbox(d)))
PB.main()
t('ambigu: run berikut rekonsiliasi -> sent, tetap 1 createPost', fb.creates == 1 and list(outbox(d).values())[0]['status'] == 'sent', (fb.creates, outbox(d)))

# 3. status lokal hilang total (crash sebelum commit) -> upstream identik -> tidak dobel
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.main()
os.remove(os.path.join(d, 'data', 'buffer-sent.json')); os.remove(os.path.join(d, 'data', 'buffer-outbox.json'))
PB.main()
t('status lokal hilang: konten identik di Buffer -> tidak dikirim ulang', fb.creates == 1, fb.creates)

# 4. ambigu lalu ternyata TIDAK ada di Buffer -> boleh kirim lagi (sekali)
PB, d = setup(CAP); fb = FakeBuffer(ambiguous_after_create=1); PB.gql = fb; PB.main(); fb.posts.clear(); PB.main()
t('ambigu tapi tidak ada di Buffer -> kirim ulang 1x (total 2 permintaan, 1 post)', fb.creates == 2 and len(fb.posts) == 1, (fb.creates, len(fb.posts)))

# 5. daftar post Buffer tidak terbaca -> fail-closed
PB, d = setup(CAP); fb = FakeBuffer(list_fails=True); PB.gql = fb; PB.main()
t('upstream tidak terbaca -> 0 createPost (fail-closed)', fb.creates == 0, fb.creates)

# 6. emergency pause
PB, d = setup(CAP, {'emergency_pause': True}); fb = FakeBuffer(); PB.gql = fb; PB.main()
t('emergency_pause -> 0 createPost', fb.creates == 0, fb.creates)

# 7. dry-run staging (cabang bukan main / env)
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; os.environ['GITHUB_REF_NAME'] = 'autopost-idempotency'; PB.main()
t('cabang staging -> 0 createPost, status tidak berubah', fb.creates == 0 and not os.path.exists(os.path.join(d, 'data', 'buffer-sent.json')), fb.creates)
os.environ.pop('GITHUB_REF_NAME'); os.environ['AUTOPOST_DRY_RUN'] = '1'; PB.main()
t('AUTOPOST_DRY_RUN -> 0 createPost', fb.creates == 0, fb.creates); os.environ.pop('AUTOPOST_DRY_RUN')

# 8. CTA tidak persis (substring di tengah kalimat / URL beda) -> ditahan
for cap, nm in (('Info. Download app Talented: pricelist.talentededucationgroup.com sekarang!\nTalented', 'CTA di tengah kalimat'),
                ('Info.\n\nDownload app Talented: pricelist-talented.com', 'URL CTA beda')):
    PB, d = setup(cap); fb = FakeBuffer(); PB.gql = fb; PB.main()
    t(nm + ' -> ditahan (0 createPost)', fb.creates == 0, fb.creates)

# 9. token tidak bocor di log error
PB, d = setup(CAP)
t('redact: API key & bearer disensor', 'SECRET' not in PB.redact('err bufkey_SECRET_1234567890 Authorization: Bearer abcdefghijklmnop') and '[REDACTED]' in PB.redact('x bufkey_SECRET_1234567890'))
t('GUARD_VERSION = 2 (workflow menolak skrip lama)', PB.GUARD_VERSION == 2)

ok = sum(R); print(f'\nHASIL: {ok}/{len(R)} PASS'); sys.exit(0 if ok == len(R) else 1)
