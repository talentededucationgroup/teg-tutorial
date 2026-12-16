"""AQ-040 r4 - uji anti-dobel & gerbang post_to_buffer.py TANPA jaringan dan TANPA token asli.
r4 menambah contoh-lawan auditor AQ-040 r3 (AP-R3-01..05): tanpa fallback mutasi kedua, kelayakan & hash config/rencana
per mutasi, QA segar + content_sha (jam nyata, bukan 2099), struktur workflow (job build tanpa secret Buffer), rilis karantina
sekali per percobaan + rekonsiliasi membukukan kuota sekali.
Jalankan: python3 tests/test_post_to_buffer_guard.py
Mencakup contoh-lawan auditor AQ-040 r2 (AP-R2-01..05): crash/timeout setelah createPost, listing tertunda, URL CDN
ditulis ulang, runner diganti/crash sebelum commit, paginasi berulang/terpotong, antrean tak terbaca, pause + config rusak,
identitas produksi, pause berubah di tengah run, instant tanpa QA, CTA X/Threads/Story, respons tanpa post id,
sukses parsial GraphQL, penolakan pasti, hitungan hasil, rencana belum ter-commit, kegagalan tulis tahan-lama."""
import datetime, importlib, json, os, shutil, subprocess, sys, tempfile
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
        self.posts, self.creates, self.inputs = [], 0, []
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
            inp = v['input']; self.creates += 1; self.inputs.append(dict(inp))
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
    if verdict:
        qa(PB, d, guid, caption, media, verdict=verdict)
    PB.remote_cfg_ok = lambda: main_cfg(d)
    PB.git_plan_committed = lambda: True
    return PB, d


def qa(PB, d, guid, text, media, verdict='LOLOS', **over):
    """verdict QA dengan jam NYATA (1 jam lalu) + content_sha isi persis; over= menimpa field (uji kedaluwarsa dst.)"""
    rv = {'verdict': verdict, 'score': 4, 'checked_at': (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)).isoformat(),
          'content_sha': PB.qa_content_sha(text, media)}
    rv.update(over); rv = {k: v for k, v in rv.items() if v is not None}
    json.dump({'items': {guid: rv}}, open(os.path.join(d, 'data', 'social-review.json'), 'w'))


def main_cfg(d):
    """tiruan GitHub API: config 'main' = file config di repo uji (ikut berubah bila file diubah)"""
    try:
        c = json.load(open(os.path.join(d, 'data', 'social-autopost.json')))
    except Exception:
        return False, 'tak terbaca', None
    PB = sys.modules['post_to_buffer']
    err = PB.strict_cfg_obj(c)
    return (err is None), (err or 'ok'), (c if err is None else None)


def run(PB, crash_after_plan=False):
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0])
    rc1 = PB.main(['plan'])
    if rc1 != 0 or crash_after_plan:
        return rc1, None
    return rc1, PB.main(['send'])


def release(d, attempt_at=None, key=None, **over):
    """rilis pemilik untuk percobaan PERSIS (attempt_at = 'at' item outbox saat ini)"""
    k, v = next(iter(outbox(d).items()))
    r = {'key': key or k, 'attempt_at': attempt_at or v['at'], 'reason': 'dicek manual: tidak ada di Buffer',
         'released_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    r.update(over)
    json.dump({'releases': [r]}, open(os.path.join(d, 'data', 'buffer-outbox-release.json'), 'w'))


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
t('R3-05 karantina -> sent juga membukukan kuota (booked)', list(outbox(d).values())[0].get('booked') is True, outbox(d))

PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB)
for p in fb.posts:
    p['src'] = 'https://buffer-media-cdn.example/rewritten.png'  # CDN tulis ulang URL: fingerprint tidak memakai URL
os.remove(os.path.join(d, 'data', 'buffer-sent.json')); os.remove(os.path.join(d, 'data', 'buffer-outbox.json')); run(PB)
t('R2-01 CDN rewrite + status lokal hilang -> 0 kiriman ulang', fb.creates == 1, fb.creates)

PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB, crash_after_plan=True)
t('R2-01 rencana tercatat sebelum mutasi (planned)', st(d) == ['planned'] and fb.creates == 0, st(d))
run(PB)
t('R2-01 runner crash/diganti sebelum kirim -> karantina (tidak tebak), 0 createPost', fb.creates == 0 and st(d) == ['quarantined'], (fb.creates, st(d)))
json.dump({'released_keys': list(outbox(d))}, open(os.path.join(d, 'data', 'buffer-outbox-release.json'), 'w')); run(PB)
t('R3-05 format rilis lama (released_keys tanpa attempt) -> tidak melepas, 0 createPost', fb.creates == 0 and st(d) == ['quarantined'], (fb.creates, st(d)))
release(d); run(PB); run(PB)
t('R2-01 pemilik melepas karantina (percobaan persis) -> kirim tepat 1x', fb.creates == 1, fb.creates)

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
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; PB.remote_cfg_ok = lambda: (False, 'emergency_pause aktif di main', None); rc = run(PB)
t('R2-03 pause diaktifkan di main saat run berjalan -> 0 createPost, not_sent', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP, {'weekly_policy': {'enabled': True, 'mode': 'staging'}}); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 kebijakan belum enforce -> 0 createPost', fb.creates == 0, fb.creates)

# --- AP-R2-04
PB, d = setup(CAP, {'mode': 'auto_reviewed', 'instant_prefixes': ['program:'], 'post_mode': 'now'}, verdict=None); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 instant tanpa verdict QA -> 0 createPost', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'mode': 'auto_reviewed', 'instant_prefixes': ['program:']}, verdict='REVISI'); fb = FakeBuffer(); PB.gql = fb; run(PB)
t('R2-04 verdict REVISI -> 0 createPost', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb
PB.x_text = lambda i: f"{i['title']} {i['link']}"  # generator lama tanpa CTA: gerbang tetap menahan
run(PB)
t('R2-04 X tanpa CTA baku persis -> ditahan', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'services': ['twitter']}); fb = FakeBuffer(chans=(XC,)); PB.gql = fb; run(PB)
t('R2-04 X dengan generator baru (CTA baku) -> lolos gerbang CTA, 1 createPost', fb.creates == 1, fb.creates)
PB, d = setup(CAP, {'stories': True}); fb = FakeBuffer(chans=(FB,)); PB.gql = fb
PB.feed = lambda name: [{'guid': 'program:uji-1', 'title': 'Uji', 'link': 'x', 'text': CAP, 'media': 'https://info.talentededucationgroup.com/s.png',
                         'pub': PB.NOW - datetime.timedelta(hours=1)}] if name == 'social-feed-story.xml' else []
qa(PB, d, 'program:uji-1', CAP, 'https://info.talentededucationgroup.com/s.png')  # QA sah: yang menahan hanya aturan CTA Story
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

# ===================== AQ-040 r3 -> r4 (AP-R3-01..05) =====================
def plan_only(PB):
    RUN[0] += 1; os.environ['GITHUB_RUN_ID'] = str(RUN[0])
    return PB.main(['plan'])


def reasons(d):
    return [v.get('reason') for v in outbox(d).values()]


# --- AP-R3-01: shareNow ditolak (message) -> TIDAK ada mutasi kedua; pause dicek ulang sebelum SETIAP mutasi
for chans, nm in (((IG,), '1 channel'), ((IG, FB), '2 channel, pause aktif setelah mutasi pertama')):
    PB, d = setup(CAP, {'mode': 'auto_reviewed', 'post_mode': 'now'}); fb = FakeBuffer(chans=chans, reject=True); PB.gql = fb
    calls = [0]
    def rc_once(d=d):
        calls[0] += 1
        return main_cfg(d) if calls[0] == 1 else (False, 'emergency_pause aktif di main', None)
    PB.remote_cfg_ok = rc_once
    rc = run(PB)
    t('R3-01 ' + nm + ': shareNow ditolak -> tepat 1 mutasi, failed, tanpa fallback addToQueue',
      fb.creates == 1 and fb.inputs[0].get('mode') == 'shareNow' and 'failed' in st(d) and rc[1] == 2
      and calls[0] == len(chans) and (len(chans) == 1 or sorted(st(d)) == ['failed', 'not_sent']), (fb.creates, fb.inputs, st(d), rc, calls))
src = open(os.path.join(SCR, 'post_to_buffer.py'), encoding='utf-8').read()
t('R3-01 kode: tidak ada lagi fallback mode addToQueue setelah penolakan', "inp['mode'] = 'addToQueue'" not in src and src.count('gql(MUT') == 1)

# --- AP-R3-02: rencana basi tidak boleh dikirim
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB); fb.chans = []; rc = PB.main(['send'])
t('R3-02 channel dihapus setelah rencana -> 0 mutasi, not_sent', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d), rc))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB); fb.chans = [dict(IG, isQueuePaused=True)]; PB.main(['send'])
t('R3-02 antrean channel di-pause setelah rencana -> 0 mutasi', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
c = json.load(open(os.path.join(d, 'data', 'social-autopost.json'))); c['do_not_post'] = ['program:lain']
json.dump(c, open(os.path.join(d, 'data', 'social-autopost.json'), 'w')); PB.main(['send'])
t('R3-02 config main berubah antara rencana & kirim -> 0 mutasi, not_sent (hash beda)', fb.creates == 0 and st(d) == ['not_sent']
  and 'berubah' in str(reasons(d)), (fb.creates, st(d), reasons(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
c = json.load(open(os.path.join(d, 'data', 'social-autopost.json'))); c['services'] = ['facebook']
PB.remote_cfg_ok = lambda c=c: (True, 'ok', c); PB.main(['send'])
t('R3-02 layanan dicabut di config main (hanya facebook) -> 0 mutasi', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
ob = json.load(open(os.path.join(d, 'data', 'buffer-outbox.json'))); k0 = next(iter(ob['items']))
ob['items'][k0]['plan']['inp']['text'] = 'teks disisipkan setelah commit\n' + CTA
json.dump(ob, open(os.path.join(d, 'data', 'buffer-outbox.json'), 'w')); PB.main(['send'])
t('R3-02 isi rencana diubah setelah di-commit (plan_sha) -> 0 mutasi', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
sp = json.load(open(os.path.join(d, 'data', 'buffer-sent.json'))); sp['daily'] = {PB.NOW.date().isoformat(): {'lain|feed': 8}}
json.dump(sp, open(os.path.join(d, 'data', 'buffer-sent.json'), 'w')); PB.main(['send'])
t('R3-02 batas harian total tercapai setelah rencana -> 0 mutasi', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
qa(PB, d, 'program:uji-1', CAP, 'https://info.talentededucationgroup.com/social/cards/uji.png', verdict='REVISI'); PB.main(['send'])
t('R3-02/03 verdict QA dicabut (REVISI) setelah rencana -> 0 mutasi', fb.creates == 0 and st(d) == ['not_sent'], (fb.creates, st(d)))

# --- AP-R3-03: QA harus segar & untuk isi persis
MED = 'https://info.talentededucationgroup.com/social/cards/uji.png'
for nm, over in (('checked_at 2000-01-01 (kedaluwarsa)', {'checked_at': '2000-01-01T00:00:00+00:00'}),
                 ('checked_at di masa depan (2099)', {'checked_at': '2099-01-01T00:00:00+00:00'}),
                 ('checked_at +1 jam (melewati toleransi 5 menit)', {'checked_at': (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)).isoformat()}),
                 ('checked_at tanpa zona waktu', {'checked_at': '2026-12-16T10:00:00'}),
                 ('checked_at 80 jam lalu (> 72 jam default)', {'checked_at': (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=80)).isoformat()}),
                 ('content_sha hilang', {'content_sha': None}),
                 ('caption berubah setelah QA', {'content_sha': None, '_text': 'Caption lama sebelum diubah.\n\n' + CTA}),
                 ('media berubah setelah QA', {'content_sha': None, '_media': 'https://info.talentededucationgroup.com/social/cards/lama.png'})):
    PB, d = setup(CAP, verdict=None); fb = FakeBuffer(); PB.gql = fb
    o = dict(over); tx, md = o.pop('_text', None), o.pop('_media', None)
    if tx or md:
        o['content_sha'] = PB.qa_content_sha(tx or CAP, md or MED)
    qa(PB, d, 'program:uji-1', CAP, MED, **o); run(PB)
    t('R3-03 ' + nm + ' -> 0 createPost (menunggu QA)', fb.creates == 0, fb.creates)
PB, d = setup(CAP, {'qa_max_age_hours': 100}, verdict=None); fb = FakeBuffer(); PB.gql = fb
qa(PB, d, 'program:uji-1', CAP, MED, checked_at=(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=80)).isoformat()); run(PB)
t('R3-03 kontrol: QA 80 jam dengan qa_max_age_hours=100 -> terkirim 1x', fb.creates == 1, fb.creates)
PB, d = setup(CAP, verdict=None); fb = FakeBuffer(); PB.gql = fb
qa(PB, d, 'program:uji-1', 'Info   program uji.\n\n' + CTA + '\nTalented Education Group', MED); run(PB)
t('R3-03 kontrol: beda spasi saja (normalisasi) -> terkirim 1x', fb.creates == 1, fb.creates)
t('R3-03 review() menulis content_sha', "v['content_sha'] = qa_content_sha(i['text'], i['media'])" in src)

# --- AP-R3-04: workflow terpisah, secret Buffer hanya di job autopost (environment + main saja); kirim butuh skrip = origin/main
wf = open(os.path.join(HERE, '..', '.github', 'workflows', 'updates-feed.yml')).read()
try:
    import yaml
    W = yaml.safe_load(wf); jobs = W['jobs']
    b_txt = json.dumps(jobs['build']); a = jobs['autopost']
    ok_struct = ('BUFFER_API_KEY' not in b_txt and 'OPENAI_API_KEY' not in b_txt and 'post_to_buffer' not in b_txt and 'verify_buffer' not in b_txt
                 and a.get('needs') == 'build' and a.get('environment') == 'autopost-production'
                 and "github.ref == 'refs/heads/main'" in str(a.get('if')) and 'BUFFER_API_KEY' in json.dumps(a)
                 and set(jobs) == {'build', 'autopost'})
except ImportError:
    ok_struct = False
t('R3-04 workflow: job build TANPA secret Buffer/OpenAI; job autopost needs build + environment autopost-production + main saja', ok_struct)
t('R3-04 workflow: guard v4, rencana di-commit sebelum kirim, tanpa "|| true" pada autopost', PB.GUARD_VERSION == 4 and wf.count("GUARD_VERSION = 4") == 2
  and 'post_to_buffer.py plan' in wf and 'post_to_buffer.py send' in wf and 'post_to_buffer.py || true' not in wf
  and wf.index('post_to_buffer.py plan') < wf.index('simpan rencana ke git') < wf.index('post_to_buffer.py send')
  and 'vars.AUTOPOST_SEND_GATE' in wf and 'GUARD_VERSION = 3' not in wf)
# git_plan_committed nyata (repo git sementara): skrip/kebijakan/config lokal beda dari origin/main -> False
PB0 = importlib.reload(importlib.import_module('post_to_buffer'))
g = tempfile.mkdtemp(); og, wk = os.path.join(g, 'origin.git'), os.path.join(g, 'wk')
genv = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
sh = lambda *c, cwd=None: subprocess.run(list(c), cwd=cwd, env=genv, check=True, capture_output=True)
sh('git', 'init', '-q', '--bare', '-b', 'main', og); sh('git', 'clone', '-q', og, wk)
for f in PB0.IMMUTABLE_AT_SEND:
    os.makedirs(os.path.join(wk, os.path.dirname(f)), exist_ok=True); open(os.path.join(wk, f), 'w').write('{"v": 1}\n')
sh('git', 'checkout', '-q', '-b', 'main', cwd=wk); sh('git', 'add', '-A', cwd=wk); sh('git', 'commit', '-q', '-m', 'x', cwd=wk); sh('git', 'push', '-q', 'origin', 'main', cwd=wk)
PB0.ROOT = wk
res = [PB0.git_plan_committed()]
for f in PB0.IMMUTABLE_AT_SEND:
    p_ = os.path.join(wk, f); orig_ = open(p_).read(); open(p_, 'w').write('# rollback\n'); res.append(PB0.git_plan_committed()); open(p_, 'w').write(orig_)
t('R3-04 git_plan_committed: identik = True; outbox/skrip/kebijakan/config lokal beda dari origin/main = False',
  res == [True, False, False, False, False] and set(PB0.IMMUTABLE_AT_SEND) == {'data/buffer-outbox.json', 'scripts/post_to_buffer.py', 'scripts/autopost_policy.py', 'data/social-autopost.json'}, res)
shutil.rmtree(g, ignore_errors=True)

# --- AP-R3-05: crash setelah mutasi sebelum status tersimpan -> rekonsiliasi sent + kuota dibukukan TEPAT sekali
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; plan_only(PB)
snap = {f: open(os.path.join(d, 'data', f), 'rb').read() for f in ('buffer-outbox.json', 'buffer-sent.json')}
PB.main(['send'])
for f, b in snap.items():
    open(os.path.join(d, 'data', f), 'wb').write(b)  # status kiriman hilang (crash sebelum commit status)
run(PB)
sp = json.load(open(os.path.join(d, 'data', 'buffer-sent.json'))); today = PB.NOW.date().isoformat(); ob1 = list(outbox(d).values())[0]
dc1 = sum((sp.get('daily') or {}).get(today, {}).values())
run(PB); run(PB)
sp2 = json.load(open(os.path.join(d, 'data', 'buffer-sent.json'))); dc2 = sum((sp2.get('daily') or {}).get(today, {}).values())
wk_n = sum(len(v) for v in (sp2.get('weekly_posts') or {}).values())
t('R3-05 crash setelah mutasi -> rekonsiliasi sent, kuota harian & mingguan dihitung TEPAT 1x, 0 kiriman ulang',
  fb.creates == 1 and st(d) == ['sent'] and ob1.get('booked') is True and dc1 == 1 and dc2 == 1 and wk_n == 1, (fb.creates, st(d), dc1, dc2, wk_n))
PB, d = setup(CAP, {'max_posts_per_day_total': 1}); fb = FakeBuffer(chans=(IG, FB)); PB.gql = fb
PB.feed = lambda name: [{'guid': 'program:uji-1', 'title': 'Uji', 'link': 'https://info.talentededucationgroup.com/x', 'text': CAP, 'media': MED,
                         'pub': PB.NOW - datetime.timedelta(hours=1)}] if name == 'social-feed.xml' else []
plan_only(PB); snap = {f: open(os.path.join(d, 'data', f), 'rb').read() for f in ('buffer-outbox.json', 'buffer-sent.json')}
PB.main(['send'])
for f, b in snap.items():
    open(os.path.join(d, 'data', f), 'wb').write(b)
run(PB)
t('R3-05 kiriman terekonsiliasi dihitung ke batas harian SEBELUM rencana baru (cap 1 -> channel ke-2 tidak dikirim)', fb.creates == 1, (fb.creates, st(d)))
# rilis sekali per percobaan
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
run(PB, crash_after_plan=True); run(PB)                              # percobaan A -> karantina
A = next(iter(outbox(d).values()))['at']; release(d)
run(PB, crash_after_plan=True)                                       # A dilepas (sekali), percobaan B direncanakan lalu crash
obB = next(iter(outbox(d).values()))
run(PB)                                                              # rilis yang sama (attempt A) tidak boleh melepas B
obB2 = next(iter(outbox(d).values()))
t('R3-05 rilis dipakai sekali: percobaan berikut (cap waktu sama) tetap karantina, 0 createPost',
  fb.creates == 0 and obB.get('released_attempts') == [A] and obB2.get('status') == 'quarantined', (fb.creates, obB, obB2))
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
run(PB, crash_after_plan=True); run(PB); A = next(iter(outbox(d).values()))['at']; release(d)
PB.NOW = PB.NOW + datetime.timedelta(minutes=1)
run(PB, crash_after_plan=True); B = next(iter(outbox(d).values()))['at']; run(PB)
t('R3-05 rilis basi (attempt_at = percobaan lama) tidak melepas percobaan baru -> 0 createPost', fb.creates == 0 and A != B and st(d) == ['quarantined'], (fb.creates, A, B, st(d)))
for nm, over in (('attempt_at salah', {'attempt_at': '2026-01-01T00:00:00+00:00'}), ('tanpa alasan', {'reason': ''}),
                 ('released_at sebelum percobaan', {'released_at': '2000-01-01T00:00:00+00:00'})):
    PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb
    run(PB, crash_after_plan=True); run(PB); release(d, **over); run(PB); run(PB)
    t('R3-05 rilis tidak sah (' + nm + ') -> tetap karantina, 0 createPost', fb.creates == 0 and st(d) == ['quarantined'], (fb.creates, st(d)))
PB, d = setup(CAP)
o_ = {'status': 'sent'}
t('R3-05 status monoton: sent tidak bisa kembali ke quarantined/pending/failed/planned',
  not any(PB.transition(o_, x) for x in ('quarantined', 'pending', 'failed', 'planned', 'released')) and o_['status'] == 'sent')
PB, d = setup(CAP); fb = FakeBuffer(); PB.gql = fb; run(PB)
ob = json.load(open(os.path.join(d, 'data', 'buffer-outbox.json'))); v0 = next(iter(ob['items'].values()))
t('R3-05 kiriman normal: booked sekali + cfg_sha/plan_sha tersimpan', v0.get('booked') is True and len(v0.get('cfg_sha') or '') == 64 and len(v0.get('plan_sha') or '') == 64, v0)

# --- CTA generator (residu r3: caption produksi tanpa CTA baku)
PB, d = setup(CAP)
xt = PB.x_text({'title': '🎓 ' + 'Judul sangat panjang ' * 30, 'link': 'https://info.talentededucationgroup.com/blog/x/?utm_source=social'})
t('CTA: teks X/Threads <= 280 dan baris terakhir = CTA baku persis', len(xt) <= 280 and xt.split('\n')[-1] == PB.CTA_LINE, (len(xt), xt[-80:]))
bu = open(os.path.join(HERE, '..', 'scripts', 'build_updates.py'), encoding='utf-8').read()
t('CTA: build_updates menambah CTA baku ke caption lama yang belum memuatnya', 'elif CTA_LINE not in' in bu and 'CLOSING = (CTA_LINE' in bu)

ok = sum(R); print(f'\nHASIL: {ok}/{len(R)} PASS'); sys.exit(0 if ok == len(R) else 1)
