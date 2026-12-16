"""AQ-040 r3 - uji anti-dobel & gerbang post_to_buffer.py TANPA jaringan dan TANPA token asli.
Jalankan: python3 tests/test_post_to_buffer_guard.py
Mencakup contoh-lawan auditor AQ-040 r2 (AP-R2-01..05): crash/timeout setelah createPost, listing tertunda, URL CDN
ditulis ulang, runner diganti/crash sebelum commit, paginasi berulang/terpotong, antrean tak terbaca, pause + config rusak,
identitas produksi, pause berubah di tengah run, instant tanpa QA, CTA X/Threads/Story, respons tanpa post id,
sukses parsial GraphQL, penolakan pasti, hitungan hasil, rencana belum ter-commit, kegagalan tulis tahan-lama."""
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
            'AUTOPOST_SEND_GATE': 'open'}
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
                return {'createPost': {'message': 'Invalid media'}}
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
          verdict='LOLOS', env=PROD_ENV):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, 'data')); os.makedirs(os.path.join(d, 'scripts'))
    cfg = {'enabled': True, 'emergency_pause': False, 'mode': 'queue', 'max_per_run': 5, 'max_age_days': 4,
           'max_queue_per_channel': 9, 'stories': False, 'reels': False,
           'weekly_policy': {'enabled': True, 'mode': 'enforce'}}
    cfg.update(cfg_extra or {})
    json.dump(cfg, open(os.path.join(d, 'data', 'social-autopost.json'), 'w'))
    if verdict:
        json.dump({'items': {guid: {'verdict': verdict, 'checked_at': '2099-01-01T00:00:00+00:00', 'score': 4}}},
                  open(os.path.join(d, 'data', 'social-review.json'), 'w'))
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
    PB.feed = lambda name: [dict(item)] if name == 'social-feed.xml' else []

    class Head:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    PB.urllib.request.urlopen = lambda *a, **k: Head()
    PB.remote_cfg_ok = lambda: (True, 'ok')
    PB.git_plan_committed = lambda: True
    return PB, d


def run(PB, crash_after_plan=False):
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0])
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
json.dump({'released_keys': list(outbox(d))}, open(os.path.join(d, 'data', 'buffer-outbox-release.json'), 'w')); run(PB); run(PB)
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
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R2-04 X tanpa CTA baku persis -> ditahan', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'stories': True}); fb = FakeBuffer(chans=(FB,)); PB.gql = fb
PB.feed = lambda name: [{'guid': 'program:uji-1', 'title': 'Uji', 'link': 'x', 'text': CAP, 'media': 'https://info.talentededucationgroup.com/s.png',
                         'pub': PB.NOW - datetime.timedelta(hours=1)}] if name == 'social-feed-story.xml' else []
run(PB)
t('R2-04 Story tanpa CTA & tanpa persetujuan pemilik -> ditahan', fb.creates == 0, fb.creates)
PB, d = setup(CAP, media='https://images.example.com/foto.png'); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 media bukan milik TEG (lisensi) -> ditahan', fb.creates == 0, fb.creates)
for cap, nm in (('Info. Download app Talented: pricelist.talentededucationgroup.com sekarang!\nTalented', 'CTA di tengah kalimat'),
                ('Info.\n\nDownload app Talented: pricelist-talented.com', 'URL CTA beda')):
    PB, d = setup(cap); fb = FakeBuffer(); PB.gql = fb; run(PB)
    t('R2-04 ' + nm + ' -> ditahan', fb.creates == 0, fb.creates)

# --- AP-R2-05
PB, d = setup(CAP); fb = FakeBuffer(reject=True); PB.gql = fb; rc = run(PB)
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
t('workflow: guard v3, rencana di-commit sebelum kirim, tanpa "|| true" pada autopost', PB.GUARD_VERSION == 3 and wf.count("GUARD_VERSION = 3") == 2
  and 'post_to_buffer.py plan' in wf and 'post_to_buffer.py send' in wf and 'post_to_buffer.py || true' not in wf
  and wf.index('post_to_buffer.py plan') < wf.index('simpan rencana ke git') < wf.index('post_to_buffer.py send')
  and 'vars.AUTOPOST_SEND_GATE' in wf)

ok = sum(R); print(f'\nHASIL: {ok}/{len(R)} PASS'); sys.exit(0 if ok == len(R) else 1)
