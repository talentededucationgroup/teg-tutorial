"""AQ-040 r4 - uji anti-dobel & gerbang post_to_buffer.py TANPA jaringan dan TANPA token asli.
Jalankan: python3 tests/test_post_to_buffer_guard.py
Mencakup contoh-lawan auditor AQ-040 r2 (AP-R2-01..05): crash/timeout setelah createPost, listing tertunda, URL CDN
ditulis ulang, runner diganti/crash sebelum commit, paginasi berulang/terpotong, antrean tak terbaca, pause + config rusak,
identitas produksi, pause berubah di tengah run, instant tanpa QA, CTA X/Threads/Story, respons tanpa post id,
sukses parsial GraphQL, penolakan pasti (r4: AP-R3-01..05 di bagian akhir), hitungan hasil, rencana belum ter-commit, kegagalan tulis tahan-lama."""
import datetime, importlib, json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
SCR = os.path.join(HERE, '..', 'scripts')
sys.path.insert(0, SCR)
R = []


def t(name, ok, info=''):
    R.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  ' + str(info)[:300]))


CTA = 'Download app Talented: pricelist.talentededucationgroup.com'
IG = {'id': '6aff3157ece6dfde5f2203ab', 'name': 'ig', 'displayName': 'IG', 'service': 'instagram', 'isQueuePaused': False}
XC = {'id': '6aff3328ece6dfde5f221865', 'name': 'x', 'displayName': 'X', 'service': 'twitter', 'isQueuePaused': False}
FB = {'id': '6aff319cece6dfde5f2206b4', 'name': 'fb', 'displayName': 'FB', 'service': 'facebook', 'isQueuePaused': False}
PROD_ENV = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'talentededucationgroup/teg-tutorial', 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_WORKFLOW_REF': 'talentededucationgroup/teg-tutorial/.github/workflows/updates-feed.yml@refs/heads/main',
            'AUTOPOST_SEND_GATE': 'open-guard6'}
RUN = [100]


class FakeBuffer:
    def __init__(self, chans=(IG,), amb=0, list_fails=False, hide_lists=0, repeat_cursor=False, endless=False,
                 no_id=False, partial=False, reject=False, queue_fails=False):
        self.posts, self.creates = [], 0
        self.chans, self.amb, self.list_fails, self.hide = list(chans), amb, list_fails, hide_lists
        self.repeat, self.endless, self.no_id, self.partial, self.reject, self.qf = repeat_cursor, endless, no_id, partial, reject, queue_fails

    def __call__(self, q, v=None):
        PB = sys.modules['post_to_buffer']
        if 'organizations' in q:
            return {'account': {'organizations': [{'id': 'org1', 'name': 'o'}]}}
        if 'channels(' in q:
            return {'channels': self.chans}
        if 'posts(' in q:
            if 'status:[scheduled]' in q.replace(' ', ''):
                if self.qf:
                    raise PB.Ambiguous('timeout')
                return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
            if self.list_fails:
                raise PB.Ambiguous('timeout')
            if self.repeat:
                return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': True, 'endCursor': 'SAMA'}}}
            if self.endless:
                n = (v or {}).get('a') or 'c0'
                return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': True, 'endCursor': n + 'x'}}}
            if self.hide:
                self.hide -= 1
                return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
            edges = [{'node': {'id': p['id'], 'channelId': p['channelId'], 'text': p['text'], 'createdAt': p['createdAt']}} for p in self.posts]
            return {'posts': {'edges': edges, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
        if 'createPost' in q:
            inp = v['input']; self.creates += 1
            if self.reject:
                return {'createPost': {'__typename': 'UjiDitolak', 'message': 'Invalid media'}}
            self.posts.append({'id': 'p%d' % self.creates, 'channelId': inp['channelId'],
                               'text': inp.get('text', '') + '  ', 'createdAt': PB.NOW.isoformat().replace('+00:00', 'Z')})
            if self.amb:
                self.amb -= 1
                raise PB.Ambiguous('The read operation timed out')
            if self.partial:
                raise PB.Ambiguous('sukses parsial GraphQL')
            if self.no_id:
                return {'createPost': {'post': {}}}
            return {'createPost': {'post': {'id': 'p%d' % self.creates}}}
        raise AssertionError('query tak terduga: ' + q[:80])


def setup(caption, cfg_extra=None, guid='program:uji-1', media='https://info.talentededucationgroup.com/social/cards/uji.png',
          verdict='LOLOS', env=PROD_ENV, stamp=True):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, 'data')); os.makedirs(os.path.join(d, 'scripts'))
    cfg = {'enabled': True, 'emergency_pause': False, 'mode': 'queue', 'max_per_run': 5, 'max_age_days': 4,
           'max_queue_per_channel': 9, 'stories': False, 'reels': False,
           'weekly_policy': {'enabled': True, 'mode': 'enforce'}}
    cfg.update(cfg_extra or {})
    cfg = {k: v for k, v in cfg.items() if v is not None}
    json.dump(cfg, open(os.path.join(d, 'data', 'social-autopost.json'), 'w'))
    now = datetime.datetime.now(datetime.timezone.utc)
    W = lambda n, o: json.dump(o, open(os.path.join(d, 'data', n), 'w'))
    W('social-log.json', {'items': [{'key': guid, 'photo': 'tanpa foto', 'credit': None, 'rendered_at': (now - datetime.timedelta(hours=2)).isoformat()}]})
    W('social-photos.json', {'items': []}); W('social-approvals.json', {'approved': {}})
    W('social-posts.json', {'items': []}); W('updates.json', {'items': []})
    import shutil as _sh
    for _f in ('post_to_buffer.py', 'autopost_policy.py'):  # 'main' memuat kode yang sama dengan yang berjalan
        _sh.copy(os.path.join(SCR, _f), os.path.join(d, 'scripts', _f))
    if media.startswith('https://info.talentededucationgroup.com/'):
        f = os.path.join(d, media.split('.com/')[1]); os.makedirs(os.path.dirname(f), exist_ok=True); open(f, 'wb').write(b'PNG-uji')
    W('social-review.json', {'items': {guid: {'verdict': verdict, 'checked_at': (now - datetime.timedelta(hours=1)).isoformat(), 'score': 4}} if verdict else {}})
    for k in list(os.environ):
        if k.startswith('GITHUB_') or k.startswith('AUTOPOST_'):
            os.environ.pop(k)
    os.environ.update(env)
    os.environ['BUFFER_API_KEY'] = 'bufkey_SECRET_1234567890'
    PB = importlib.reload(importlib.import_module('post_to_buffer'))
    AP = importlib.import_module('autopost_policy')
    AP.gate = lambda *a, **k: (True, 'uji')
    AP.load_whitelist = lambda: {'items': []}
    AP.sort_key = lambda *a, **k: 0
    PB.ROOT = d
    for n, f in (('CFG_P', 'social-autopost.json'), ('SENT_P', 'buffer-sent.json'), ('OUTBOX_P', 'buffer-outbox.json'),
                 ('REVIEW_P', 'social-review.json'), ('RELEASE_P', 'buffer-outbox-release.json')):
        setattr(PB, n, os.path.join(d, 'data', f))
    item = {'guid': guid, 'title': 'Uji', 'link': 'https://info.talentededucationgroup.com/x',
            'text': caption, 'media': media, 'pub': PB.NOW - datetime.timedelta(hours=1)}
    PB.feed = lambda name, text=None: [dict(item)] if (name or text) == 'social-feed.xml' else []

    class Head:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    PB.urllib.request.urlopen = lambda *a, **k: Head()
    PB.remote_cfg_ok = lambda: (True, 'ok')
    PB.git_plan_committed = lambda: True
    # 'origin/main' tiruan = direktori uji; rencana dianggap sudah ter-push (berkas outbox sebelum fase kirim)
    main = {}
    def fetch(): pass
    def read_main(p, rev=None, binary=False):
        if p in main: v = main[p]
        elif p.endswith('.xml'): v = p
        elif p == 'data/buffer-outbox.json': v = main.setdefault('_plan', open(os.path.join(d, p)).read())
        elif p == 'data/buffer-sent.json' and os.path.exists(os.path.join(d, p)): v = main.setdefault('_sent', open(os.path.join(d, p)).read())
        else:
            with open(os.path.join(d, p), 'rb') as fh: v = fh.read()
            return v if binary else v.decode('utf-8')
        return v.encode('utf-8') if binary and isinstance(v, str) else v
    revs = []
    def main_rev():
        return main.get('_rev', 'a' * 40)
    PB.fetch_main, PB.read_main, PB._main, PB.main_rev = fetch, read_main, main, main_rev
    PB.live_sha = lambda u: PB.local_sha(u)
    if verdict == 'LOLOS' and stamp:
        PB.stamp_cli(guid)
    return PB, d


def run(PB, crash_after_plan=False):
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0]); PB._main.pop('_plan', None); PB._main.pop('_sent', None)
    rc1 = PB.main(['plan'])
    if rc1 != 0 or crash_after_plan:
        return rc1, None
    return rc1, PB.main(['send'])


def outbox(d):
    try:
        return json.load(open(os.path.join(d, 'data', 'buffer-outbox.json')))['items']
    except Exception:
        return {}


def st(d):
    return [v.get('status') for v in outbox(d).values()]


def release(PB, d, **kw):
    k, ob = next(iter(outbox(d).items()))
    r = {'id': 'rel-1', 'key': k, 'attempt': ob.get('attempt'), 'approved_by': 'pemilik', 'approved_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'reason': 'dicek manual: tidak ada di Buffer'}
    r.update(kw)
    json.dump({'releases': [r]}, open(os.path.join(d, 'data', 'buffer-outbox-release.json'), 'w'))
    return r


CAP = 'Info program uji.\n\n' + CTA + '\nTalented Education Group'

# --- dasar
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB); run(PB)
t('normal: 2 run = 1 createPost, outbox sent + post id', fb.creates == 1 and st(d) == ['sent'] and list(outbox(d).values())[0].get('post_id') == 'p1', (fb.creates, outbox(d)))

# --- AP-R2-01
PB, d = setup(CAP); fb = FakeBuffer(amb=1); PB.gql = fb; rc = run(PB)
t('R2-01 ambigu: pending, exit 2, 1 createPost', fb.creates == 1 and st(d) == ['pending'] and rc[1] == 2, (fb.creates, st(d), rc))
fb.hide = 2; run(PB); run(PB)
t('R2-01 listing tertunda ([]) -> KARANTINA, tidak kirim ulang', fb.creates == 1 and st(d) == ['quarantined'], (fb.creates, st(d)))
run(PB)
t('R2-01 listing muncul kemudian -> karantina jadi sent, tetap 1 post', fb.creates == 1 and st(d) == ['sent'], (fb.creates, st(d)))

PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB)
for p in fb.posts:
    p['src'] = 'https://buffer-media-cdn.example/rewritten.png'  # CDN tulis ulang URL: fingerprint tidak memakai URL
os.remove(os.path.join(d, 'data', 'buffer-sent.json')); os.remove(os.path.join(d, 'data', 'buffer-outbox.json')); run(PB)
t('R2-01 CDN rewrite + status lokal hilang -> 0 kiriman ulang', fb.creates == 1, fb.creates)

PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB, crash_after_plan=True)
t('R2-01 rencana tercatat sebelum mutasi (planned)', st(d) == ['planned'] and fb.creates == 0, st(d))
run(PB)
t('R2-01 runner crash/diganti sebelum kirim -> karantina (tidak tebak), 0 createPost', fb.creates == 0 and st(d) == ['quarantined'], (fb.creates, st(d)))
release(PB, d); run(PB); run(PB)
t('R2-01 pemilik melepas karantina -> kirim tepat 1x', fb.creates == 1, fb.creates)

PB, d = setup(CAP); fb = FakeBuffer(no_id=True); PB.gql = fb; rc = run(PB)
t('R2-01 sukses tanpa post id -> ambigu (pending), exit 2', st(d) == ['pending'] and rc[1] == 2, (st(d), rc))
PB, d = setup(CAP); fb = FakeBuffer(partial=True); PB.gql = fb; rc = run(PB)
t('R2-01/05 sukses parsial GraphQL -> ambigu, tidak ditimpa failed', st(d) == ['pending'] and rc[1] == 2, (st(d), rc))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.git_plan_committed = lambda: False; rc = run(PB)
t('R2-01 rencana belum ada di origin/main -> 0 createPost', fb.creates == 0 and rc[1] == 3, (fb.creates, rc))

PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
orig = PB.save_json
def boom(p, *a, **k):
    if p.endswith('buffer-outbox.json'):
        raise OSError('disk penuh')
    return orig(p, *a, **k)
PB.save_json = boom
try:
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0]); PB.main(['plan'])
    crashed = False
except OSError:
    crashed = True
t('R2-01 tulis rencana gagal -> run berhenti sebelum fase kirim, 0 createPost', crashed and fb.creates == 0, (crashed, fb.creates))

# --- AP-R2-02
for nm, kw in (('cursor berulang', {'repeat_cursor': True}), ('paginasi tanpa akhir', {'endless': True}),
               ('daftar post tak terbaca', {'list_fails': True}), ('antrean tak terbaca', {'queue_fails': True})):
    PB, d = setup(CAP); fb = FakeBuffer(**kw); PB.gql = fb; rc = run(PB)
    t('R2-02 ' + nm + ' -> fail-closed exit 3, 0 createPost', fb.creates == 0 and rc[0] == 3, (fb.creates, rc))

# --- AP-R2-03
PB, d = setup(CAP, {'emergency_pause': True}); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-03 emergency_pause -> 0', fb.creates == 0, fb.creates)
PB, d = setup(CAP); open(os.path.join(d, 'data', 'social-autopost.json'), 'w').write('{"enabled": true, "emergency_pause": tru')
fb = FakeBuffer(); PB.gql = fb; rc = run(PB)
t('R2-03 pause lalu JSON rusak -> 0 createPost, exit 3', fb.creates == 0 and rc[0] == 3, (fb.creates, rc))
for nm, extra in (('emergency_pause hilang', {'emergency_pause': None}), ('enabled hilang', {'enabled': None}),
                  ('emergency_pause "false" (string)', {'emergency_pause': 'false'})):
    c = {'enabled': True, 'emergency_pause': False, 'weekly_policy': {'enabled': True, 'mode': 'enforce'}, 'mode': 'queue'}
    c.update(extra); c = {k: v for k, v in c.items() if v is not None}
    PB, d = setup(CAP); json.dump(c, open(os.path.join(d, 'data', 'social-autopost.json'), 'w')); fb = FakeBuffer(); PB.gql = fb; run(PB)
    t('R2-03 ' + nm + ' -> 0 createPost', fb.creates == 0, fb.creates)
for nm, env in (('di luar CI (env kosong)', {}), ('cabang staging', dict(PROD_ENV, GITHUB_REF='refs/heads/autopost-idempotency')),
                ('gerbang AUTOPOST_SEND_GATE tertutup', {k: v for k, v in PROD_ENV.items() if k != 'AUTOPOST_SEND_GATE'}),
                ('workflow lain', dict(PROD_ENV, GITHUB_WORKFLOW_REF='talentededucationgroup/teg-tutorial/.github/workflows/x.yml@refs/heads/main'))):
    PB, d = setup(CAP, env=env); fb = FakeBuffer(); PB.gql = fb; run(PB)
    t('R2-03 ' + nm + ' -> dry run, 0 createPost, outbox tidak ditulis', fb.creates == 0 and not outbox(d), (fb.creates, outbox(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.remote_cfg_ok = lambda: (False, 'emergency_pause aktif di main'); rc = run(PB)
t('R2-03 pause diaktifkan di main saat run berjalan -> 0 createPost, not_sent', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP, {'weekly_policy': {'enabled': True, 'mode': 'staging'}}); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 kebijakan belum enforce -> 0 createPost', fb.creates == 0, fb.creates)

# --- AP-R2-04
PB, d = setup(CAP, {'mode': 'auto_reviewed', 'instant_prefixes': ['program:'], 'post_mode': 'now'}, verdict=None); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 instant tanpa verdict QA -> 0 createPost', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'mode': 'auto_reviewed', 'instant_prefixes': ['program:']}, verdict='REVISI'); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 verdict REVISI -> 0 createPost', fb.creates == 0, fb.creates)
PB, d = setup('Info tanpa CTA baku', {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R2-04 X tanpa CTA baku persis -> ditahan', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'stories': True}); fb = FakeBuffer(chans=(FB,)); PB.gql = fb
PB.feed = lambda name, text=None: [{'guid': 'program:uji-1', 'title': 'Uji', 'link': 'x', 'text': CAP, 'media': 'https://info.talentededucationgroup.com/s.png',
                         'pub': PB.NOW - datetime.timedelta(hours=1)}] if (name or text) == 'social-feed-story.xml' else []
run(PB)
t('R2-04 Story tanpa CTA & tanpa persetujuan pemilik -> ditahan', fb.creates == 0, fb.creates)
PB, d = setup(CAP, media='https://images.example.com/foto.png'); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 media bukan milik TEG (lisensi) -> ditahan', fb.creates == 0, fb.creates)
for cap, nm in (('Info. Download app Talented: pricelist.talentededucationgroup.com sekarang!\nTalented', 'CTA di tengah kalimat'),
                ('Info.\n\nDownload app Talented: pricelist-talented.com', 'URL CTA beda')):
    PB, d = setup(cap); fb = FakeBuffer(); PB.gql = fb; run(PB)
    t('R2-04 ' + nm + ' -> ditahan', fb.creates == 0, fb.creates)

# --- AP-R2-05
PB, d = setup(CAP); fb = FakeBuffer(reject=True); PB.gql = fb; PB.DEFINITE_REJECT = frozenset({'UjiDitolak'}); rc = run(PB)
sent = json.load(open(os.path.join(d, 'data', 'buffer-sent.json')))
t('R2-05 penolakan pasti -> failed, exit 2, hitungan jujur (sent 0, failed 1)', st(d) == ['failed'] and rc[1] == 2 and sent.get('last_counts', {}).get('sent') == 0 and sent['last_counts'].get('failed') == 1, (st(d), rc, sent.get('last_counts')))
PB, d = setup(CAP, {'max_per_run': 1}); fb = FakeBuffer(chans=(IG, FB)); PB.gql = fb; run(PB)
sent = json.load(open(os.path.join(d, 'data', 'buffer-sent.json')))
t('R2-05 hitungan sent = jumlah createPost nyata', sent['last_counts']['sent'] == fb.creates == 1, (sent.get('last_counts'), fb.creates))
PB, d = setup(CAP)
t('R2-05 fingerprint dinormalisasi huruf besar & spasi', PB.fingerprint('c', 'Halo  DUNIA\n') == PB.fingerprint('c', 'halo dunia'))
os.environ['GITHUB_TOKEN'] = 'ghs_TOKENSECRET123456'
t('redact: API key, bearer, GITHUB_TOKEN disensor', all(x not in PB.redact('bufkey_SECRET_1234567890 Bearer abcdefghijklmnop ghs_TOKENSECRET123456') for x in ('SECRET_', 'abcdefghijklmnop', 'TOKENSECRET')))
os.environ.pop('GITHUB_TOKEN')
wf = open(os.path.join(HERE, '..', '.github', 'workflows', 'updates-feed.yml')).read()
t('workflow: guard v6, rencana di-commit sebelum kirim, tanpa "|| true" pada autopost', PB.GUARD_VERSION == 6 and wf.count("GUARD_VERSION = 6") == 2
  and 'post_to_buffer.py plan' in wf and 'post_to_buffer.py send' in wf and 'post_to_buffer.py || true' not in wf
  and wf.index('post_to_buffer.py plan') < wf.index('simpan rencana ke git') < wf.index('post_to_buffer.py send')
  and 'vars.AUTOPOST_SEND_GATE' in wf)

# ====================== AQ-040 r4: contoh-lawan auditor r3 (AP-R3-01..05) ======================
import glob, io, contextlib
import yaml
iso = lambda **kw: (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**kw)).isoformat()
rj = lambda d, n: json.load(open(os.path.join(d, 'data', n)))
wj = lambda d, n, o: json.dump(o, open(os.path.join(d, 'data', n), 'w'))
first = lambda d: next(iter(outbox(d).values()))

# --- AP-R3-01
PB, d = setup(CAP, {'post_mode': 'now'}); fb = FakeBuffer(reject=True); PB.gql = fb; PB.DEFINITE_REJECT = frozenset({'UjiDitolak'}); rc = run(PB)
t('R3-01 shareNow ditolak -> tepat 1 createPost, tanpa cadangan antrean, failed', fb.creates == 1 and st(d) == ['failed'] and rc[1] == 2, (fb.creates, st(d), rc))
PB, d = setup(CAP, {'post_mode': 'now', 'max_per_run': 5}); fb = FakeBuffer(chans=(IG, FB)); PB.gql = fb
calls = []
PB.remote_cfg_ok = lambda: (calls.append(1) or len(calls) == 1, 'emergency_pause aktif di main'); rc = run(PB)
t('R3-01 jeda aktif di antara dua kiriman -> kiriman ke-2 tidak terjadi; cek ulang per mutasi', fb.creates == 1 and len(calls) == 2 and sorted(st(d)) == ['not_sent', 'sent'], (fb.creates, len(calls), st(d)))
src = open(os.path.join(SCR, 'post_to_buffer.py')).read()
t('R3-01 hanya ada satu pemanggilan createPost di kode', src.count('gql(MUT') == 1, src.count('gql(MUT'))
PB, d = setup(CAP); fb = FakeBuffer(); real = fb.__call__
def odd(q, v=None):
    if 'createPost' in q:
        fb.creates += 1; return {'createPost': None}
    return real(q, v)
PB.gql = odd; rc = run(PB); run(PB)
t('R3-01 respons tak dikenal -> tidak pasti -> karantina, tetap 1 createPost', fb.creates == 1 and st(d) == ['quarantined'], (fb.creates, st(d)))


# ====================== AQ-040 r6: contoh-lawan auditor r5 (AP-R5-01/02) ======================
# gql ASLI dipakai untuk createPost; hanya lapisan HTTP yang ditiru, jadi klasifikasi galat ikut teruji.
import io as _io, urllib.error as _ue
class _Resp(_io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False
def r6(nm, jawab, tercipta=False, cfg=None, cap=CAP, teks=True, want=('quarantined',)):
    """run 1: jawaban aneh (post mungkin tercipta tetapi belum terlihat di daftar). run 2-3: tidak boleh ada createPost kedua.
    Bila tercipta: daftar baru memperlihatkannya pada run 4 -> sent lewat rekonsiliasi."""
    PB, d = setup(cap, cfg); fb = FakeBuffer(); asli = PB.gql; n = [0]
    def buka(req, timeout=None):
        if getattr(req, 'full_url', None) != PB.API: return lama(req, timeout=timeout)
        n[0] += 1; body = json.loads(req.data)
        if tercipta:
            fb.posts.append({'id': 'live%d' % n[0], 'channelId': body['variables']['input']['channelId'], 'text': body['variables']['input'].get('text', ''),
                             'createdAt': PB.NOW.isoformat()})
        j = jawab(req) if callable(jawab) else jawab
        if isinstance(j, Exception): raise j
        return _Resp(j if isinstance(j, bytes) else json.dumps(j).encode())
    lama = PB.urllib.request.urlopen; PB.urllib.request.urlopen = buka
    tampil = [False]
    def g(q, v=None):
        if 'createPost' in q: return asli(q, v)
        if 'posts(' in q and 'status:[scheduled]' not in q.replace(' ', '') and not tampil[0]:
            return {'posts': {'edges': [], 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
        return fb(q, v)
    PB.gql = g
    try:
        rc = run(PB); s1 = st(d); run(PB); run(PB)
        t('R6 ' + nm + ' -> pending lalu karantina, 1 createPost dalam 3 run, exit 2', n[0] == 1 and s1 == ['pending'] and st(d) == ['quarantined'] and rc[1] == 2, (n[0], s1, st(d), rc))
        t('R6 ' + nm + ' -> tidak pernah dihitung terkirim/failed', rj(d, 'buffer-sent.json')['last_counts'].get('sent') == 0 and rj(d, 'buffer-sent.json')['last_counts'].get('failed') == 0)
        if tercipta:
            tampil[0] = True; run(PB)
            t('R6 ' + nm + ' -> post terlihat belakangan: sent lewat rekonsiliasi, tetap 1 createPost', n[0] == 1 and st(d) == ['sent'], (n[0], st(d)))
    finally:
        PB.urllib.request.urlopen = lama
_he = lambda c: (lambda req: _ue.HTTPError('https://api', c, 'x', {}, _io.BytesIO(b'{}')))
r6('AP-R5-01 {createPost:null}+errors, post tercipta', {'data': {'createPost': None}, 'errors': [{'message': 'Resolver failed after mutation'}]}, tercipta=True)
r6('AP-R5-01 data null + errors', {'data': None, 'errors': [{'message': 'x'}]})
r6('AP-R5-01 errors tanpa data', {'errors': [{'message': 'x'}]})
r6('AP-R5-02 message tanpa tipe, post tercipta', {'data': {'createPost': {'message': 'Something went wrong'}}}, tercipta=True)
r6('AP-R5-02 tipe penolakan tidak terdaftar', {'data': {'createPost': {'__typename': 'InvalidInputError', 'message': 'x'}}})
for _c in (400, 401, 403, 404, 409, 422, 429, 500, 502):
    r6('AP-R5-02 HTTP %d' % _c, _he(_c), tercipta=_c in (400, 429, 502))
r6('timeout setelah post tercipta', lambda req: TimeoutError('timed out'), tercipta=True)
r6('JSON rusak', b'{"data":')
r6('JSON bukan objek', [])
r6('post bukan objek', {'data': {'createPost': {'post': 'abc'}}})
r6('post id kosong', {'data': {'createPost': {'__typename': 'PostActionSuccess', 'post': {'id': ''}}}})
# AQ-040 r7 (AP-R6-02): bentuk jawaban rusak/bersarang tidak boleh crash, tidak boleh jadi 'failed', tetap 1 createPost walau proses dilanjutkan
def r7_gql(fb, n, jawab):
    asli = fb.__call__
    def g(q, v=None):
        if 'createPost' in q:
            n[0] += 1; return {'createPost': jawab}
        return asli(q, v)
    return g
class _Meledak(dict):
    def get(self, *a): raise KeyError('rusak')
R7 = [('__typename list', {'__typename': []}), ('__typename dict', {'__typename': {'a': [1]}}), ('__typename angka', {'__typename': 7, 'message': 'x'}),
      ('__typename list + message dict', {'__typename': ['InvalidInputError'], 'message': {'x': []}}), ('post list', {'__typename': 'PostActionSuccess', 'post': [{'id': 'p1'}]}),
      ('post.id dict', {'__typename': 'PostActionSuccess', 'post': {'id': {'id': 'p1'}}}), ('post.id list', {'post': {'id': ['p1']}}), ('createPost list', [{'post': {'id': 'p1'}}]),
      ('createPost teks', 'ok'), ('objek meledak saat dibaca', _Meledak()), ('message bersarang dalam', {'message': [[[[{}]]]]})]
for nm, jawab in R7:
    for tipe_uji in (False, True):  # True: ada tipe penolakan terdaftar, supaya pemeriksaan keanggotaan benar-benar dijalankan
        PB, d = setup(CAP); fb = FakeBuffer(); n = [0]; PB.gql = r7_gql(fb, n, jawab)
        if tipe_uji: PB.DEFINITE_REJECT = frozenset({'TipeUjiTerbukti'})
        galat = None
        try: run(PB)
        except Exception as e: galat = e
        s1 = st(d)
        try: run(PB); run(PB)
        except Exception as e: galat = galat or e
        t(f'R7 {nm} (daftar tolak {"terisi" if tipe_uji else "kosong"}) -> tanpa crash, pending lalu karantina, 1 createPost dalam 3 run',
          galat is None and s1 == ['pending'] and st(d) == ['quarantined'] and n[0] == 1, (repr(galat), s1, st(d), n[0]))
for nm, jawab in [('post null ikut dikirim', {'__typename': 'TipeUjiTerbukti', 'post': None, 'message': 'x'}), ('post bukan objek', {'__typename': 'TipeUjiTerbukti', 'post': 'p1'}), ('message bukan teks', {'__typename': 'TipeUjiTerbukti', 'message': {'a': 1}})]:
    PB, d = setup(CAP); PB.DEFINITE_REJECT = frozenset({'TipeUjiTerbukti'}); PB.gql = lambda q, v=None, j=jawab: {'createPost': j}; hasil = None
    try: PB.create_post({})
    except PB.Ambiguous: hasil = 'ambigu'
    except Exception as e: hasil = repr(e)
    t('R7 tipe terdaftar tetapi bentuk aneh (' + nm + ') -> tetap tidak pasti, bukan failed', hasil == 'ambigu', hasil)
t('R6 DEFINITE_REJECT kosong sampai kontrak Buffer terbukti', setup(CAP)[0].DEFINITE_REJECT == frozenset())
# Story tanpa teks tidak punya fingerprint: tidak bisa direkonsiliasi, jadi wajib tetap karantina (bukan dikirim ulang)
PB, d = setup(CAP)
ob_ = {'items': {'g|story|c': {'status': 'pending', 'run': 'lama', 'fp': PB.fingerprint('c', ''), 'plan': {}}}}
PB.reconcile(ob_, {'lain': PB.NOW}, {}, 'baru')
t('R6 Story tanpa teks: pending -> karantina, tidak dikirim ulang', ob_['items']['g|story|c']['status'] == 'quarantined' and ob_['items']['g|story|c']['fp'] is None and 'quarantined' in PB.BLOCKING, ob_)

def between(PB, d, change):
    """rencana dulu, lalu keadaan berubah, baru fase kirim"""
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0]); PB._main.pop('_plan', None); PB._main.pop('_sent', None)
    r1 = PB.main(['plan']); n = len(outbox(d)); change(); return r1, n, PB.main(['send'])


# --- AP-R3-02
def case(name, change, cfg=None, chans=(IG,), want='not_sent', **kw):
    PB, d = setup(CAP, cfg, **kw); fb = FakeBuffer(chans=chans); PB.gql = fb
    rc = between(PB, d, lambda: change(PB, d, fb))
    t(name, rc[1] == 1 and fb.creates == 0 and st(d) == [want], (rc, fb.creates, outbox(d)))
def cfgmod(**kw):
    def f(PB, d, fb):
        c = rj(d, 'social-autopost.json'); c.update(kw); wj(d, 'social-autopost.json', c)
    return f
case('R3-02 semua channel hilang sebelum kirim -> 0 createPost', lambda PB, d, fb: setattr(fb, 'chans', []))
case('R3-02 channel dijeda di Buffer -> 0', lambda PB, d, fb: setattr(fb, 'chans', [dict(IG, isQueuePaused=True)]))
case('R3-02 jenis layanan channel berubah -> 0', lambda PB, d, fb: setattr(fb, 'chans', [dict(IG, service='facebook')]))
for nm, kw in (('services dibatasi', {'services': ['facebook']}), ('do_not_post', {'do_not_post': ['program:uji-1']}), ('jeda darurat', {'emergency_pause': True}),
               ('enabled dimatikan', {'enabled': False}), ('kebijakan kembali staging', {'weekly_policy': {'enabled': True, 'mode': 'staging'}}), ('dry_run', {'dry_run': True})):
    case('R3-02 konfigurasi main berubah (' + nm + ') -> 0', lambda PB, d, fb, kw=kw: PB._main.update({'data/social-autopost.json': json.dumps(dict(rj(d, 'social-autopost.json'), **kw))}))
case('R3-02 antrean channel menjadi penuh -> 0', lambda PB, d, fb: setattr(PB, 'queued_counts', lambda orgs: {IG['id']: 99}))
case('R3-02 antrean tidak terbaca -> 0', lambda PB, d, fb: setattr(fb, 'qf', True))
case('R3-02 kuota harian terpakai setelah rencana -> 0', lambda PB, d, fb: wj(d, 'buffer-sent.json', dict(rj(d, 'buffer-sent.json'), daily={PB.NOW.date().isoformat(): {'lain|feed': 8}})))
case('R3-02 gerbang kebijakan kini menolak -> 0', lambda PB, d, fb: setattr(sys.modules['autopost_policy'], 'gate', lambda *a, **k: (False, 'kuota-minggu-penuh')))
def other_caption(PB, d, fb):
    old = PB.feed; PB.feed = lambda n, text=None: [dict(x, text='Isi baru\n' + CTA) for x in old(n, text)]
case('R3-02 caption di feed berubah setelah rencana -> 0', other_caption)
case('R3-02 rencana di berkas diubah -> 0', lambda PB, d, fb: (lambda o: (next(iter(o['items'].values()))['plan']['inp'].update(text='disusupi'), wj(d, 'buffer-outbox.json', o)))(rj(d, 'buffer-outbox.json')))
case('R3-02 rencana di main berbeda -> 0', lambda PB, d, fb: PB._main.update({'data/buffer-outbox.json': '{"items":{}}'}))
def nomain(PB, d, fb):
    def f(): raise OSError('jaringan')
    PB.fetch_main = f
case('R3-02 main tidak terbaca -> 0', nomain)
case('R3-02 gerbang ditutup setelah rencana -> 0 (fase kirim dry run)', lambda PB, d, fb: os.environ.pop('AUTOPOST_SEND_GATE'), want='planned')
case('R3-02 konten sudah tampil di Buffer sebelum kirim -> tidak dikirim lagi, dihitung sent',
     lambda PB, d, fb: fb.posts.append({'id': 'x9', 'channelId': IG['id'], 'text': CAP, 'createdAt': PB.NOW.isoformat()}), want='sent')

# --- AP-R3-03
def qa(name, mut, cfg=None, n=0, **kw):
    PB, d = setup(CAP, cfg, **kw); fb = FakeBuffer(); PB.gql = fb; mut(PB, d); run(PB)
    t(name, fb.creates == n, (fb.creates, outbox(d)))
def rvmod(**kw):
    def f(PB, d):
        r = rj(d, 'social-review.json'); r['items']['program:uji-1'].update(kw); wj(d, 'social-review.json', r)
    return f
def logmod(**kw):
    def f(PB, d):
        r = rj(d, 'social-log.json'); r['items'][0].update(kw); wj(d, 'social-log.json', r)
    return f
qa('R3-03 kontrol: QA sah & terikat isi -> 1 kiriman', lambda PB, d: None, n=1)
qa('R3-03 LOLOS tahun 2000 tanpa metadata render (contoh auditor) -> 0', lambda PB, d: (rvmod(checked_at='2000-01-01T00:00:00+00:00')(PB, d), wj(d, 'social-log.json', {'items': []})))
qa('R3-03 LOLOS tahun 2000, render ada -> 0', rvmod(checked_at='2000-01-01T00:00:00+00:00'))
qa('R3-03 checked_at masa depan (2099) -> 0', rvmod(checked_at='2099-01-01T00:00:00+00:00'))
qa('R3-03 checked_at tanpa zona waktu -> 0', rvmod(checked_at='2026-12-16T09:00:00'))
qa('R3-03 checked_at rusak -> 0', rvmod(checked_at='kemarin'))
qa('R3-03 render tidak tercatat -> 0', logmod(rendered_at=None))
qa('R3-03 render masa depan -> 0', logmod(rendered_at=iso(days=2)))
qa('R3-03 render ulang setelah QA -> 0', logmod(rendered_at=iso(minutes=-5)))
qa('R3-03 LOLOS tanpa stempel isi (putusan lama per guid) -> 0', lambda PB, d: None, stamp=False)
qa('R3-03 caption berubah setelah QA -> 0', lambda PB, d: other_caption(PB, d, None))
qa('R3-03 byte gambar berubah setelah QA -> 0', lambda PB, d: open(os.path.join(d, 'social/cards/uji.png'), 'wb').write(b'gambar lain'))
qa('R3-03 situs menyajikan gambar lama/berbeda -> 0', lambda PB, d: setattr(PB, 'live_sha', lambda u: 'beda'))
qa('R3-03 berkas gambar hilang -> 0', lambda PB, d: os.remove(os.path.join(d, 'social/cards/uji.png')))
qa('R3-03 lisensi: foto brosur kampus tanpa izin tercatat -> 0', logmod(photo='Foto: Kampus X (brosur resmi)', credit='Foto: Kampus X (brosur resmi)'))
PB, d = setup(CAP)
L = lambda c, ph=(): PB.license_of('g', [{'key': 'g', 'photo': c, 'credit': None if c == 'tanpa foto' else c}], ph)
t('R3-03 lisensi: CC BY/CC0 Commons, foto Talented, grafis sendiri sah; NC, tanpa lisensi, foto diblokir tidak',
  L('Foto: A / Wikimedia Commons, CC BY 2.0') and L('Foto: A / Wikimedia Commons, CC0') and L('Foto: Talented Umum') and L('tanpa foto')
  and not L('Foto: A / Wikimedia Commons, CC BY-NC 2.0') and not L('Foto: A') and not L('')
  and not L('Foto: A / Wikimedia Commons, CC BY 2.0', [{'author': 'A', 'blocked': True}]) and PB.license_of('tak-ada', [], []) is None)
PB, d = setup(CAP, stamp=False); rvmod(verdict='REVISI')(PB, d)
t('R3-03 stempel QA menolak putusan bukan LOLOS', PB.stamp_cli('program:uji-1') == 1 and 'approved' not in rj(d, 'social-review.json')['items']['program:uji-1'])
ALL = [dict(IG, service=s) for s in PB.SERVICES]
long_ = {'guid': 'g', 'title': '🎓 ' + 'Judul panjang sekali ' * 20, 'link': 'https://pricelist.talentededucationgroup.com/?tab=news&utm_source=social', 'media': 'https://info.talentededucationgroup.com/a.png',
         'text': ('Paragraf isi panjang.\n' * 400) + CTA + '\nTalented Education Group\n#Tag'}
lim = {'twitter': 280, 'threads': 280, 'google': 1490, 'tiktok': 2000, 'youtube': 4900}
bad = []
for kind in ('feed', 'reel'):
    for ch in ALL:
        inp = PB.build(kind, ch, long_, {'_draft': False})
        if inp and (not PB.cta_ok(kind, ch['service'], inp, {}) or len(inp['text']) > lim.get(ch['service'], 10**9)):
            bad.append((kind, ch['service'], len(inp['text'])))
t('R3-03 CTA persis & batas panjang di semua platform (caption sangat panjang)', not bad, bad)
x = PB.x_text(long_)
t('R3-03 X: link utuh + CTA baris sendiri, <= 280', long_['link'] in x.split('\n') and x.split('\n')[-1] == CTA and len(x) <= 280, x)
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R3-03 X dengan caption ber-CTA -> terkirim 1x, teks memuat CTA', fb.creates == 1 and CTA in fb.posts[0]['text'].split('\n')[-1], fb.posts)
import build_updates as BU
old_close = 'Isi.\n\nTalented Education Group | PT. Pilar Pendidikan Internasional\nGuiding Futures, Creating Opportunities.'
r_ = BU.ensure_cta(old_close).split('\n')
t('R3-03 generator: caption berpenutup lama mendapat 1 baris CTA tepat di atas penutup, idempoten', r_.count(CTA) == 1 and r_[r_.index(CTA) + 1].startswith('Talented Education Group |')
  and BU.ensure_cta('\n'.join(r_)) == '\n'.join(r_) and BU.CLOSING.split('\n')[0] == CTA, r_)

# --- AP-R3-04
W = yaml.safe_load(wf); jobs = W['jobs']
raw = {p: open(p).read() for p in glob.glob(os.path.join(HERE, '..', '.github', 'workflows', '*.yml'))}
import check_workflow_secrets as CWS
t('R3-04/R4B-03 setiap job yang memakai secret Buffer ber-environment autopost-production + if main (analisis workflow)',
  CWS.analyze_dir(os.path.join(HERE, '..', '.github', 'workflows'))['violations'] == [], CWS.analyze_dir(os.path.join(HERE, '..', '.github', 'workflows')))
t('R3-04 job riset/feed tanpa kunci Buffer; kunci hanya di job ber-environment', 'BUFFER' not in json.dumps(jobs['build']) and all(
  j.get('environment') == 'autopost-production' and "refs/heads/main" in str(j.get('if'))
  for p in raw for j in yaml.safe_load(raw[p])['jobs'].values() if 'BUFFER_API_KEY' in json.dumps(j)))
t('R3-04 job autopost terpisah, setelah build, satu per satu', jobs['autopost']['needs'] == 'build' and jobs['autopost']['concurrency']['cancel-in-progress'] is False)
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.KEY = ''; run(PB)
t('R3-04 tanpa kunci (rahasia lama dihapus / rollback workflow lama) -> 0 createPost', fb.creates == 0 and not outbox(d))

# --- AP-R3-05
def quarantine():
    PB, d = setup(CAP); fb = FakeBuffer(amb=1); PB.gql = fb; run(PB); fb.posts.clear(); run(PB); return PB, d, fb
PB, d, fb = quarantine(); a1 = first(d)['attempt']
r1 = release(PB, d); fb.amb = 1; run(PB); run_after = fb.creates; fb.posts.clear(); run(PB); run(PB)
t('R3-05 pelepasan sekali pakai: upaya ke-2 yang tidak pasti TIDAK ikut terlepas', run_after == 2 and fb.creates == 2 and st(d) == ['quarantined'] and first(d)['attempt'] != a1, (run_after, fb.creates, st(d)))
used = rj(d, 'buffer-outbox.json')['consumed_releases']
t('R3-05 jejak pelepasan tersimpan (id, upaya, oleh, alasan)', used.get('rel-1', {}).get('ref', '').endswith(a1) and used['rel-1']['approved_by'] == 'pemilik', used)
release(PB, d, id='rel-1'); run(PB)
t('R3-05 id pelepasan yang sama untuk upaya baru -> ditolak', fb.creates == 2 and st(d) == ['quarantined'], (fb.creates, st(d)))
for nm, kw in (('upaya salah', {'attempt': 'x'}), ('kunci salah', {'key': 'x'}), ('tanpa pemberi izin', {'approved_by': ''}), ('tanpa alasan', {'reason': None}),
               ('waktu sebelum upaya', {'approved_at': '2026-01-01T00:00:00+00:00'}), ('waktu masa depan', {'approved_at': '2099-01-01T00:00:00+00:00'})):
    PB, d, fb = quarantine(); release(PB, d, **kw); run(PB)
    t('R3-05 pelepasan tidak sah (' + nm + ') -> tetap karantina', fb.creates == 1 and st(d) == ['quarantined'], (fb.creates, st(d)))
PB, d, fb = quarantine(); json.dump({'released_keys': list(outbox(d))}, open(os.path.join(d, 'data', 'buffer-outbox-release.json'), 'w')); run(PB)
t('R3-05 format lama released_keys (dapat dipakai berulang) diabaikan', fb.creates == 1 and st(d) == ['quarantined'])
# crash setelah mutasi diterima, sebelum status tersimpan -> rekonsiliasi membukukan kuota sebelum rencana baru
PB, d = setup(CAP, {'daily_caps_by_kind': {'feed': {'instagram': 1}}}); fb = FakeBuffer(); PB.gql = fb; o_ap = PB.apply_book
def crash(*a, **k): raise KeyboardInterrupt('runner mati')
PB.apply_book = crash
try: run(PB)
except KeyboardInterrupt: pass
PB.apply_book = o_ap
t('R3-05 crash setelah diterima: mutasi 1, belum dibukukan', fb.creates == 1 and not rj(d, 'buffer-sent.json').get('daily'), rj(d, 'buffer-sent.json'))
old = PB.feed; PB.feed = lambda n, text=None: old(n, text) + [dict(x, guid='program:uji-2', title='Lain', text='Konten lain\n' + CTA) for x in old(n, text)]
lg = rj(d, 'social-log.json'); lg['items'].append(dict(lg['items'][0], key='program:uji-2')); wj(d, 'social-log.json', lg)
rv = rj(d, 'social-review.json'); rv['items']['program:uji-2'] = {k: v for k, v in rv['items']['program:uji-1'].items() if k != 'approved'}; wj(d, 'social-review.json', rv); PB.stamp_cli('program:uji-2')
run(PB); s1 = rj(d, 'buffer-sent.json'); run(PB); s2 = rj(d, 'buffer-sent.json')
t('R3-05 kuota harian terisi dari rekonsiliasi -> konten lain tidak melampaui batas 1/hari', fb.creates == 1 and sum(sum(v.values()) for v in s1['daily'].values()) == 1, (fb.creates, s1))
t('R3-05 pembukuan idempoten', s1['daily'] == s2['daily'] and s1['weekly_posts'] == s2['weekly_posts'] and len(s2['sent']) == 1, (s1, s2))
PB, d = setup(CAP, {'daily_caps_by_kind': {'feed': {'instagram': 1}}}); fb = FakeBuffer(amb=1); PB.gql = fb; run(PB)
t('R3-05 status tidak pasti hari ini memakan kuota', len(PB.uncertain_today(PB.load_outbox())) == 1)
PB, d = setup(CAP); fb = FakeBuffer(amb=1); PB.gql = fb; run(PB)
y = PB.NOW - datetime.timedelta(days=1); fb.posts[0]['createdAt'] = y.isoformat(); run(PB)
t('R3-05 rekonsiliasi memakai tanggal diterima, bukan tanggal run', list(rj(d, 'buffer-sent.json')['daily']) == [y.date().isoformat()], rj(d, 'buffer-sent.json')['daily'])
ob = {'status': 'sent'}
try: PB.set_status(ob, 'planned'); back = True
except PB.FailClosed: back = False
t('R3-05 status monoton: sent tidak bisa mundur', not back and ob['status'] == 'sent')


# --- tiap lapis diuji sendiri (mutan: satu lapis dicabut = uji gagal)
def why(name, change, reason):
    PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; between(PB, d, lambda: change(PB, d, fb))
    t(name, fb.creates == 0 and reason in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
why('lapis: konfigurasi lain berubah -> berhenti', lambda PB, d, fb: PB._main.update({'data/social-autopost.json': json.dumps(dict(rj(d, 'social-autopost.json'), max_age_days=5))}), 'konfigurasi main berubah')
why('lapis: rencana lokal disusupi -> berhenti', lambda PB, d, fb: (lambda o: (next(iter(o['items'].values()))['plan']['inp'].update(text='disusupi'), wj(d, 'buffer-outbox.json', o)))(rj(d, 'buffer-outbox.json')), 'rencana berubah')
why('lapis: QA dicabut setelah rencana -> 0', lambda PB, d, fb: rvmod(verdict='TOLAK')(PB, d), 'qa_bukan_lolos')
why('lapis: situs menyajikan media lain saat kirim -> 0', lambda PB, d, fb: setattr(PB, 'live_sha', lambda u: 'beda'), 'media di situs berbeda')
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.live_sha = lambda u: None; run(PB)
t('lapis: media situs tak terverifikasi -> tidak masuk rencana', not outbox(d), outbox(d))
PB, d = setup(CAP); L_ = 'https://info.talentededucationgroup.com/x'; inp_ = {'text': CAP, 'assets': [{'image': {'url': 'https://info.talentededucationgroup.com/m.png'}}]}
sh_ = PB.approval_sha('g', 'feed', 'x', 't', L_, inp_, ['m'], 'lic')
q_ = lambda chk, ren: PB.qa_issue({'verdict': 'LOLOS', 'checked_at': chk, 'approved': {'feed|x': sh_}}, ren, 'g', 'feed', 'x', 't', L_, inp_, ['m'], 'lic')
t('lapis: qa_issue menolak putusan lebih lama dari render', q_(iso(hours=-1), iso(hours=-2)) is None and q_(iso(hours=-2), iso(hours=-1)) == 'qa_basi')
fb = FakeBuffer(); PB.gql = fb; run(PB); sn = rj(d, 'buffer-sent.json'); n0 = json.dumps(sn['daily']); it_ = first(d)['plan']
t('lapis: pembukuan kunci yang sama dua kali = sekali', PB.apply_book(sn, sys.modules['autopost_policy'], {}, {}, {}, it_, it_['sv']) == 0 and json.dumps(sn['daily']) == n0, sn['daily'])
t('lapis: QA lebih tua dari batas umur ditolak; batas tidak sah = ditolak', q_(iso(hours=-73), iso(hours=-74)) == 'qa_kedaluwarsa'
  and PB.qa_issue({'verdict': 'LOLOS', 'checked_at': iso(hours=-1)}, iso(hours=-2), 'g', 'feed', 'x', 't', L_, inp_, ['m'], 'lic', 'abc') == 'qa_kedaluwarsa')

# --- git nyata (repo lokal sementara): pembacaan main & bukti rencana ter-push, tanpa jaringan
import subprocess, shutil
g = tempfile.mkdtemp(); G = lambda *a, cwd=g: subprocess.run(['git', '-c', 'user.name=u', '-c', 'user.email=u@x', *a], cwd=cwd, check=True, capture_output=True)
G('init', '-q', '--bare', '-b', 'main', 'o.git'); G('clone', '-q', 'o.git', 'a'); G('clone', '-q', 'o.git', 'b')
A_, B_ = os.path.join(g, 'a'), os.path.join(g, 'b')
os.makedirs(os.path.join(A_, 'data')); wj(A_, 'buffer-outbox.json', {'v': 1}); os.makedirs(os.path.join(A_, 'scripts')); open(os.path.join(A_, 'scripts', 'post_to_buffer.py'), 'w').write('v4'); G('add', '-A', cwd=A_); G('commit', '-qm', '1', cwd=A_); G('push', '-q', 'origin', 'HEAD:main', cwd=A_)
for k in list(os.environ):
    if k.startswith('GITHUB_') or k.startswith('AUTOPOST_'): os.environ.pop(k)
PB = importlib.reload(sys.modules['post_to_buffer']); PB.ROOT = A_
c1 = PB.git_plan_committed(); wj(A_, 'buffer-outbox.json', {'v': 2}); c2 = PB.git_plan_committed(); wj(A_, 'buffer-outbox.json', {'v': 1}); open(os.path.join(A_, 'scripts', 'post_to_buffer.py'), 'w').write('lama'); c3 = PB.git_plan_committed()
G('fetch', '-q', cwd=B_); G('checkout', '-q', '-B', 'main', 'origin/main', cwd=B_); wj(B_, 'buffer-outbox.json', {'v': 3}); G('commit', '-qam', '3', cwd=B_); G('push', '-q', 'origin', 'HEAD:main', cwd=B_)
PB.fetch_main(); t('R3-02 git nyata: rencana belum ter-push terdeteksi; perubahan main dari run lain terbaca', c1 and not c2 and not c3 and json.loads(PB.read_main('data/buffer-outbox.json')) == {'v': 3}, (c1, c2))
try: PB.read_main('data/tidak-ada.json'); miss = False
except Exception: miss = True
t('R3-02 git nyata: berkas hilang di main = exception (berhenti)', miss); shutil.rmtree(g)


# ====================== AQ-040 r5: contoh-lawan auditor r4b (AP-R4B-01..02) ======================
# --- AP-R4B-01: QA mengikat teks akhir per platform, link kanonik, byte SEMUA aset (termasuk video alternatif Story), hak
def feedmod(**kw):
    def f(PB, d, *_):
        old = PB.feed; PB.feed = lambda n, text=None: [dict(x, **kw) for x in old(n, text)]
    return f
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R4B-01 kontrol X: QA sah -> 1 kiriman', fb.creates == 1, (fb.creates, outbox(d)))
for nm, mut in (('judul berubah (caption & gambar sama)', feedmod(title='Judul lain')),
                ('link berubah (caption & gambar sama)', feedmod(link='https://info.talentededucationgroup.com/lain')),
                ('link beda huruf host (kanonik sama, teks beda)', feedmod(link='https://INFO.talentededucationgroup.com/x'))):
    for svc_, chs in (('instagram', None), ('twitter', ['twitter'])):
        PB, d = setup(CAP, {'services': chs} if chs else None); fb = FakeBuffer(chans=(XC,) if chs else (IG,)); PB.gql = fb; mut(PB, d); run(PB)
        t('R4B-01 ' + nm + ' [' + svc_ + '] -> 0 createPost', fb.creates == 0, (fb.creates, outbox(d)))
qa('R4B-01 byte gambar diganti di URL sama (situs ikut menyajikan byte baru) -> 0',
   lambda PB, d: open(os.path.join(d, 'social/cards/uji.png'), 'wb').write(b'PNG-uji-v2'))
qa('R4B-01 hak/lisensi berubah (grafis sendiri -> foto Talented, tetap sah) -> 0', logmod(photo='Foto: Talented Umum', credit='Foto: Talented Umum'))
qa('R4B-01 hak dicabut (foto CC BY diblokir) -> 0', lambda PB, d: (logmod(photo='Foto: A / Wikimedia Commons, CC BY 2.0', credit='Foto: A / Wikimedia Commons, CC BY 2.0')(PB, d), PB.stamp_cli('program:uji-1'),
   wj(d, 'social-photos.json', {'items': [{'author': 'A', 'blocked': True}]})))
PB, d = setup(CAP); feedmod(link='http://info.talentededucationgroup.com/x')(PB, d); PB.stamp_cli('program:uji-1'); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R4B-01 link bukan https (tidak kanonik) -> 0 createPost walau distempel', fb.creates == 0, (fb.creates, PB.canonical_link('http://info.talentededucationgroup.com/x')))
t('R4B-01 canonical_link: host kecil, port 443 & fragmen dibuang; kredensial/spasi/http ditolak',
  PB.canonical_link('https://INFO.Talentededucationgroup.com:443/a?b=1#c') == 'https://info.talentededucationgroup.com/a?b=1'
  and PB.canonical_link('https://u:p@x.example/') is None and PB.canonical_link('https://x.com/a b') is None and PB.canonical_link('ftp://x.com') is None)
# link panjang: tidak pernah dipotong menjadi link rusak (r4b :273-275)
PB, d = setup(CAP)
bad_x = []
for n_ in range(10, 400, 7):
    it_ = {'title': '🎓 Judul ' * 40, 'link': 'https://info.talentededucationgroup.com/' + 'a' * n_, 'text': CAP}
    xt = PB.x_text(it_)
    if xt and (it_['link'] not in xt.split('\n') or len(xt) > 280 or xt.split('\n')[-1] != CTA):
        bad_x.append(n_)
t('R4B-01 X/Threads: link selalu utuh di barisnya (atau ditahan), <= 280, CTA baris terakhir, untuk semua panjang link', not bad_x, bad_x)
PB, d = setup(CAP, {'services': ['twitter']}); feedmod(link='https://info.talentededucationgroup.com/' + 'p' * 300)(PB, d); PB.stamp_cli('program:uji-1')
fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R4B-01 X dengan link > 280 -> ditahan, tidak ada link terpotong terkirim', fb.creates == 0, fb.posts)
inp_x = {'text': 'Judul https://info.talentededucationgroup.com/x-terpo\n' + CTA, 'assets': [{'image': {'url': 'https://info.talentededucationgroup.com/m.png'}}]}
t('R4B-01 qa_issue: link X tidak utuh -> link_x_tidak_utuh', PB.qa_issue({'verdict': 'LOLOS', 'checked_at': iso(hours=-1)}, iso(hours=-2), 'g', 'feed', 'twitter', 't',
  'https://info.talentededucationgroup.com/x-terpotong', inp_x, ['m'], 'lic') == 'link_x_tidak_utuh')
t('R4B-01 approval_sha berubah bila judul/link/byte/hak/URL aset berubah', len({PB.approval_sha(*a) for a in (
  ('g', 'feed', 'x', 't', 'https://a.com/', inp_x, ['m'], 'L'), ('g', 'feed', 'x', 't2', 'https://a.com/', inp_x, ['m'], 'L'),
  ('g', 'feed', 'x', 't', 'https://a.com/b', inp_x, ['m'], 'L'), ('g', 'feed', 'x', 't', 'https://a.com/', inp_x, ['m2'], 'L'),
  ('g', 'feed', 'x', 't', 'https://a.com/', inp_x, ['m'], 'L2'),
  ('g', 'feed', 'x', 't', 'https://a.com/', dict(inp_x, assets=[{'image': {'url': 'https://info.talentededucationgroup.com/n.png'}}]), ['m'], 'L'))}) == 6)
t('R4B-01 media_shas gagal-tertutup: satu aset tak terbaca = None', PB.media_shas({'assets': [{'image': {'url': 'u1'}}, {'video': {'url': 'u2'}}]}, lambda u: 'h' if u == 'u1' else None) is None
  and PB.media_shas({'assets': [{'image': {}}]}, lambda u: 'h') is None and PB.media_shas({'assets': []}, lambda u: 'h') is None)
# Story: video alternatif ikut di-hash
def story_setup():
    SM = 'https://info.talentededucationgroup.com/social/cards/uji%20Story.png'
    PB, d = setup('', {'stories': True, 'story_without_cta_owner_approved': True, 'services': ['facebook']}, media=SM, stamp=False)
    for nm_, b_ in (('uji Story.png', b'PNG-story'), ('uji Reel.mp4', b'MP4-video-v1')):
        open(os.path.join(d, 'social', 'cards', nm_), 'wb').write(b_)
    item = {'guid': 'program:uji-1', 'title': 'Uji', 'link': 'https://info.talentededucationgroup.com/x', 'text': '', 'media': SM, 'pub': PB.NOW - datetime.timedelta(hours=1)}
    PB.feed = lambda name, text=None: [dict(item)] if (name or text) == 'social-feed-story.xml' else []
    PB.stamp_cli('program:uji-1')
    fb = FakeBuffer(chans=(FB,)); PB.gql = fb
    return PB, d, fb
PB, d, fb = story_setup(); run(PB)
vid = [a for p_ in [first(d)['plan']['inp']] for a in p_['assets'] if 'video' in a] if outbox(d) else []
t('R4B-01 kontrol Story: video alternatif terkirim 1x dengan hash video', fb.creates == 1 and vid, (fb.creates, outbox(d)))
PB, d, fb = story_setup(); open(os.path.join(d, 'social', 'cards', 'uji Reel.mp4'), 'wb').write(b'MP4-video-LAIN'); run(PB)
t('R4B-01 byte video alternatif Story berubah setelah QA -> 0 createPost', fb.creates == 0, (fb.creates, outbox(d)))

# --- AP-R4B-01 + 02: pemeriksaan ulang di fase kirim memakai revisi MAIN (bukan checkout)
why('R4B-01 byte media di main berubah setelah rencana (situs ikut) -> ditahan',
    lambda PB, d, fb: (PB._main.update({'social/cards/uji.png': 'PNG-baru'}), setattr(PB, 'live_sha', lambda u: PB.hashlib.sha256(b'PNG-baru').hexdigest())), 'qa_bukan_untuk_isi_ini')
why('R4B-01 situs tidak bisa diunduh saat kirim -> ditahan (gagal-tertutup)', lambda PB, d, fb: setattr(PB, 'live_sha', lambda u: None), 'tidak terverifikasi')
why('R4B-01 main menyajikan byte beda dari situs -> ditahan', lambda PB, d, fb: PB._main.update({'social/cards/uji.png': 'PNG-lain'}), 'media di situs berbeda')
def main_json(path, fn):
    def f(PB, d, fb):
        o = json.loads(PB.read_main(path)); fn(o); PB._main[path] = json.dumps(o)
    return f
why('R4B-02 QA dicabut HANYA di main (checkout masih LOLOS) -> ditahan', main_json('data/social-review.json', lambda o: o['items']['program:uji-1'].update(verdict='TOLAK')), 'qa_bukan_lolos')
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
between(PB, d, lambda: main_json('data/social-review.json', lambda o: o['items'].pop('program:uji-1'))(PB, d, fb))
t('R4B-02 QA dihapus di main, berkas lokal tetap LOLOS -> 0 createPost', fb.creates == 0 and rj(d, 'social-review.json')['items']['program:uji-1']['verdict'] == 'LOLOS', (fb.creates, first(d).get('reason')))
why('R4B-02 hak/lisensi dicabut di main (log render) -> ditahan', main_json('data/social-log.json', lambda o: o['items'][0].update(photo='Foto: Kampus X (brosur resmi)')), 'lisensi_tidak_terbukti')
why('R4B-02 render ulang di main setelah QA -> ditahan', main_json('data/social-log.json', lambda o: o['items'][0].update(rendered_at=iso(minutes=-1))), 'qa_basi')
def main_feed(PB, d, fb):
    old = PB.feed; PB._main['social-feed.xml'] = 'FEED-MAIN-BARU'
    PB.feed = lambda n, text=None: [dict(x, text='Isi main baru\n' + CTA) for x in old('social-feed.xml')] if text == 'FEED-MAIN-BARU' else old(n, text)
why('R4B-02 feed di main berubah (checkout lama) -> ditahan', main_feed, 'isi feed berubah')
def approvals_gate(PB, d):
    AP_ = sys.modules['autopost_policy']
    AP_.gate = lambda item, sent, now, pol, wl, manual, meta, reserved, approvals: (bool(approvals.get(item['guid'])), 'butuh_persetujuan')
    wj(d, 'social-approvals.json', {'approved': {'program:uji-1': {'by': 'manajer'}}})
PB, d = setup(CAP); approvals_gate(PB, d); fb = FakeBuffer(); PB.gql = fb
between(PB, d, lambda: main_json('data/social-approvals.json', lambda o: o['approved'].clear())(PB, d, fb))
t('R4B-02 persetujuan dicabut di main -> 0 createPost', fb.creates == 0 and 'butuh_persetujuan' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
PB, d = setup(CAP); approvals_gate(PB, d); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R4B-02 kontrol persetujuan ada di main -> 1 createPost', fb.creates == 1, fb.creates)
why('R4B-02 kebijakan (autopost_policy.py) di main berbeda dari yang berjalan -> berhenti',
    lambda PB, d, fb: PB._main.update({'scripts/autopost_policy.py': '# kebijakan baru\n'}), 'kode yang berjalan')
why('R4B-02 skrip kirim di main berbeda dari yang berjalan -> berhenti', lambda PB, d, fb: PB._main.update({'scripts/post_to_buffer.py': '# v6\n'}), 'kode yang berjalan')
why('R4B-02 rencana dicabut di main (status not_sent) -> berhenti',
    main_json('data/buffer-outbox.json', lambda o: next(iter(o['items'].values())).update(status='not_sent')), 'rencana di main')
# run bersaing & kuota tidak pasti
def rival(status, same_fp=True, ck=None):
    def f(o):
        k0, v0 = next(iter(o['items'].items()))
        r = json.loads(json.dumps(v0)); r.update(status=status, run='999.1', attempt='999.1:x')
        if not same_fp: r['fp'] = 'lain'
        if ck: r['plan']['ck'] = ck
        o['items'][k0.replace('program:uji-1', 'program:rival')] = r
    return f
why('R4B-02 run bersaing: konten identik pending di outbox main -> ditahan', main_json('data/buffer-outbox.json', rival('pending')), 'run_bersaing')
why('R4B-02 run bersaing: konten identik planned (run lain) di main -> ditahan', main_json('data/buffer-outbox.json', rival('planned')), 'run_bersaing')
for nm, fn in (('rencana run lain (status planned) hari ini', rival('planned', same_fp=False)), ('kiriman pending (tak pasti)', rival('pending', same_fp=False)),
               ('kiriman karantina', rival('quarantined', same_fp=False))):
    PB, d = setup(CAP, {'daily_caps_by_kind': {'feed': {'instagram': 1}}}); fb = FakeBuffer(); PB.gql = fb
    between(PB, d, lambda: main_json('data/buffer-outbox.json', fn)(PB, d, fb))
    t('R4B-02 kuota konservatif: ' + nm + ' di main memakan kuota -> 0 createPost', fb.creates == 0 and 'kuota' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
PB, d = setup(CAP, {'daily_caps_by_kind': {'feed': {'instagram': 1}}}); fb = FakeBuffer(); PB.gql = fb
between(PB, d, lambda: main_json('data/buffer-sent.json', lambda o: o.update(daily={PB.NOW.date().isoformat(): {IG['id'] + '|feed': 1}}))(PB, d, fb))
t('R4B-02 kuota: pembukuan main lebih tinggi dari lokal -> dipakai yang lebih tinggi, 0 createPost', fb.creates == 0 and 'kuota' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
between(PB, d, lambda: main_json('data/buffer-sent.json', lambda o: o.update(daily={'kemarin': {'x': 99}}))(PB, d, fb))
t('R4B-02 kontrol kuota: data hari lain tidak menahan -> 1 createPost', fb.creates == 1, (fb.creates, first(d).get('reason')))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
sys.modules['autopost_policy'].gate = lambda item, sent, *a, **k: (not sent.get('kuota_minggu_main_penuh'), 'kuota-minggu-penuh')
between(PB, d, lambda: main_json('data/buffer-sent.json', lambda o: o.update(kuota_minggu_main_penuh=True))(PB, d, fb))
t('R4B-02 kebijakan diuji juga terhadap pembukuan MAIN (run lain sudah memakai kuota minggu) -> 0 createPost', fb.creates == 0 and 'kuota-minggu-penuh' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
# fingerprint Buffer segar TEPAT sebelum mutasi: post identik muncul saat unduh media (run bersaing) -> tidak dobel
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
def plan_then(PB, d, fb):
    real = PB.live_sha
    def racing(u):
        if not fb.posts:
            fb.posts.append({'id': 'rival1', 'channelId': IG['id'], 'text': CAP, 'createdAt': PB.NOW.isoformat()})
        return real(u)
    PB.live_sha = racing
between(PB, d, lambda: plan_then(PB, d, fb))
t('R4B-02 post identik dibuat run lain selama pemeriksaan -> fingerprint segar menangkap, 0 createPost, sent (rekonsiliasi)',
  fb.creates == 0 and st(d) == ['sent'], (fb.creates, st(d)))
# main bergerak selama pemeriksaan: diperiksa ulang dengan revisi terbaru; terus bergerak = berhenti
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; seq = iter(['1' * 40, '2' * 40] + ['2' * 40] * 10)
PB.main_rev = lambda: next(seq); run(PB)
t('R4B-02 main bergerak sekali -> periksa ulang revisi baru, lalu 1 createPost', fb.creates == 1, (fb.creates, outbox(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; cnt_ = [0]
def moving():
    cnt_[0] += 1; return ('%040x' % cnt_[0])
PB.main_rev = moving; run(PB)
t('R4B-02 main terus bergerak -> berhenti tanpa createPost', fb.creates == 0 and 'terus bergerak' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; mov = [0]
def move_after_qa_revoke():
    mov[0] += 1
    if mov[0] == 2:  # revisi baru muncul di antara pemeriksaan & mutasi: isinya mencabut QA
        main_json('data/social-review.json', lambda o: o['items']['program:uji-1'].update(verdict='TOLAK'))(PB, d, fb)
    return ('%040x' % min(mov[0], 2))
between(PB, d, lambda: setattr(PB, 'main_rev', move_after_qa_revoke))
t('R4B-02 QA dicabut di commit main yang masuk SELAMA pemeriksaan -> terdeteksi saat ulang, 0 createPost', fb.creates == 0 and 'qa_bukan_lolos' in str(first(d).get('reason')), (fb.creates, first(d).get('reason')))
# tidak ada duplikat: dua run berturut-turut + status lokal hilang
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB); os.remove(os.path.join(d, 'data', 'buffer-outbox.json')); run(PB); run(PB)
t('R4B-02 tanpa duplikat: 3 run (outbox lokal hilang di tengah) -> tetap 1 createPost', fb.creates == 1, fb.creates)
# gerbang v5: nilai lama 'open' (dipakai skrip v3/v4) tidak membuka v5
PB, d = setup(CAP, env=dict(PROD_ENV, AUTOPOST_SEND_GATE='open')); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R4B-03 gerbang bernilai lama "open" -> v5 tidak kirim (dry run)', fb.creates == 0 and not outbox(d), fb.creates)
import re as _re
olds = [subprocess.run(['git', 'show', c + ':scripts/post_to_buffer.py'], cwd=os.path.join(HERE, '..'), capture_output=True).stdout.decode() for c in ('c2eab52', '2973536', '7adc9c4', 'e4b6d1f')]
t('R4B-03 skrip lama (r3/r4/r4b/r5-awal) hanya menerima AUTOPOST_SEND_GATE == "open" -> gerbang "open-guard6" menolak rollback',
  all(o_ and _re.search(r"AUTOPOST_SEND_GATE'\)\s*!=\s*'open'", o_) for o_ in olds) and PB.SEND_GATE_VALUE == 'open-guard6', [bool(o_) for o_ in olds])

ok = sum(R); print(f'\nHASIL: {ok}/{len(R)} PASS'); sys.exit(0 if ok == len(R) else 1)
