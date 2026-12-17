"""AQ-040 r5 (AP-R4B-03): dry run TERISOLASI ujung-ke-ujung, TANPA token production dan TANPA jaringan luar.

- origin/main = repo git bare lokal; checkout runner = clone (git nyata: fetch, show, rev-parse, push rencana).
- Buffer = server GraphQL TIRUAN di 127.0.0.1 (mencatat setiap createPost); kunci = string tiruan, bukan kunci production.
- Situs media = server statis 127.0.0.1 yang menyajikan berkas repo (byte media benar-benar diunduh & di-hash).
- Kebijakan = autopost_policy.py ASLI (item manual pemilik), skrip = kandidat persis (disalin dari scripts/).
- Socket ke alamat selain 127.0.0.1 diblokir: bukti tidak ada lalu lintas ke api.buffer.com / GitHub / situs.
Jalankan: python3 tests/test_autopost_e2e_mock.py
"""
import datetime, hashlib, http.server, importlib, json, os, shutil, socket, subprocess, sys, tempfile, threading, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', 'scripts')
R = []
BLOCKED = []


def t(name, ok, info=''):
    R.append(bool(ok)); print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else '  ' + str(info)[:400]))


# ---- isolasi jaringan: hanya loopback
_connect = socket.socket.connect
def _guard(self, addr):
    host = addr[0] if isinstance(addr, tuple) else str(addr)
    if host not in ('127.0.0.1', 'localhost', '::1'):
        BLOCKED.append(host)
        raise OSError('E2E: jaringan luar diblokir -> ' + str(host))
    return _connect(self, addr)
socket.socket.connect = _guard
for k in ('HTTP_PROXY', 'http_proxy', 'HTTPS_PROXY', 'https_proxy', 'ALL_PROXY', 'all_proxy'):
    os.environ.pop(k, None)
os.environ['NO_PROXY'] = os.environ['no_proxy'] = '127.0.0.1,localhost'

MOCK_KEY = 'mock-e2e-bukan-kunci-production-0000'
IG = {'id': '6aff3157ece6dfde5f2203ab', 'name': 'ig', 'displayName': 'IG', 'service': 'instagram', 'isQueuePaused': False}
XC = {'id': '6aff3328ece6dfde5f221865', 'name': 'x', 'displayName': 'X', 'service': 'twitter', 'isQueuePaused': False}
CTA = 'Download app Talented: pricelist.talentededucationgroup.com'


class Buffer:
    posts, creates, auth = [], [], set()
    null_errors = False   # AP-R5-01: createPost null + errors padahal post tercipta
    sembunyi = False      # daftar post belum memperlihatkan post baru (eventual consistency)


class BufH(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        Buffer.auth.add(self.headers.get('Authorization'))
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        q, v = body['query'], body.get('variables') or {}
        if 'organizations' in q:
            data = {'account': {'organizations': [{'id': 'org-e2e', 'name': 'e2e'}]}}
        elif 'channels(' in q:
            data = {'channels': [IG, XC]}
        elif 'posts(' in q:
            if 'status:[scheduled]' in q.replace(' ', ''):
                edges = []
            else:
                edges = [{'node': {k: p[k] for k in ('id', 'channelId', 'text', 'createdAt')}} for p in ([] if Buffer.sembunyi else Buffer.posts)]
            data = {'posts': {'edges': edges, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}}
        elif 'createPost' in q:
            inp = v['input']; pid = 'e2e-%d' % (len(Buffer.creates) + 1)
            Buffer.creates.append(inp)
            Buffer.posts.append({'id': pid, 'channelId': inp['channelId'], 'text': inp.get('text', ''),
                                 'createdAt': datetime.datetime.now(datetime.timezone.utc).isoformat()})
            data = {'createPost': None if Buffer.null_errors else {'__typename': 'PostActionSuccess', 'post': {'id': pid}}}
        else:
            data = None
        isi = {'data': data} if data is not None else {'errors': [{'message': 'query tak dikenal'}]}
        if Buffer.null_errors and 'createPost' in q:
            isi['errors'] = [{'message': 'Resolver failed after mutation'}]
        out = json.dumps(isi).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(out)))
        self.end_headers(); self.wfile.write(out)


def serve(handler):
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


g = tempfile.mkdtemp(prefix='e2e-autopost-')
G = lambda *a, cwd=g: subprocess.run(['git', '-c', 'user.name=e2e', '-c', 'user.email=e2e@x', *a], cwd=cwd, check=True, capture_output=True)
G('init', '-q', '--bare', '-b', 'main', 'origin.git'); G('clone', '-q', 'origin.git', 'w')
W = os.path.join(g, 'w')
os.makedirs(os.path.join(W, 'scripts')); os.makedirs(os.path.join(W, 'data')); os.makedirs(os.path.join(W, 'social', 'cards'))
for f in ('post_to_buffer.py', 'autopost_policy.py'):
    shutil.copy(os.path.join(SRC, f), os.path.join(W, 'scripts', f))
class SiteH(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
site = serve(lambda *a, **k: SiteH(*a, directory=W, **k))
SITE = 'http://127.0.0.1:%d/' % site.server_port
buf = serve(BufH)

now = datetime.datetime.now(datetime.timezone.utc)
GUID = 'program:e2e-1'
MEDIA = 'https://info.talentededucationgroup.com/social/cards/e2e.png'
LINK = 'https://info.talentededucationgroup.com/blog/e2e/?utm_source=social&utm_campaign=e2e&utm_content=program-e2e-1'
CAP = 'Info program uji e2e.\n\n' + CTA + '\nTalented Education Group | PT. Pilar Pendidikan Internasional'
open(os.path.join(W, 'social', 'cards', 'e2e.png'), 'wb').write(b'\x89PNG e2e poster v1')
J = lambda n, o: json.dump(o, open(os.path.join(W, 'data', n), 'w'), ensure_ascii=False, indent=1)
CFG = {'enabled': True, 'emergency_pause': False, 'mode': 'queue', 'max_per_run': 5, 'max_age_days': 4, 'max_queue_per_channel': 9,
       'stories': False, 'reels': False, 'owner_manual_guids': [GUID], 'weekly_policy': {'enabled': True, 'mode': 'enforce'}}
J('social-autopost.json', CFG)
J('social-log.json', {'items': [{'key': GUID, 'photo': 'tanpa foto', 'credit': None, 'rendered_at': (now - datetime.timedelta(hours=2)).isoformat()}]})
J('social-photos.json', {'items': []}); J('social-approvals.json', {'approved': {}}); J('social-posts.json', {'items': []}); J('updates.json', {'items': []})
J('social-review.json', {'items': {GUID: {'verdict': 'LOLOS', 'checked_at': (now - datetime.timedelta(hours=1)).isoformat(), 'score': 4}}})
J('buffer-sent.json', {'sent': []})
pub = (now - datetime.timedelta(hours=1)).strftime('%a, %d %b %Y %H:%M:%S +0000')
from xml.sax.saxutils import escape as X
open(os.path.join(W, 'social-feed.xml'), 'w').write(
    f'<?xml version="1.0"?><rss><channel><item><guid>{GUID}</guid><title>Uji e2e</title><link>{X(LINK)}</link>'
    f'<description>{X(CAP)}</description><pubDate>{pub}</pubDate><enclosure url="{MEDIA}" type="image/png"/></item></channel></rss>')
open(os.path.join(W, 'social-feed-story.xml'), 'w').write('<rss><channel></channel></rss>')
open(os.path.join(W, 'social-feed-reels.xml'), 'w').write('<rss><channel></channel></rss>')

# ---- modul kandidat dimuat dari checkout runner (kode yang berjalan = kode di main)
for k in list(os.environ):
    if k.startswith(('GITHUB_', 'AUTOPOST_', 'BUFFER_', 'OPENAI_')):
        os.environ.pop(k)
os.environ['BUFFER_API_KEY'] = MOCK_KEY
sys.path.insert(0, os.path.join(W, 'scripts'))
PB = importlib.import_module('post_to_buffer')
AP = importlib.import_module('autopost_policy')
t('isolasi: modul kandidat dari checkout runner, kunci = tiruan', os.path.dirname(PB.__file__) == os.path.join(W, 'scripts') and PB.KEY == MOCK_KEY)
PB.API = 'http://127.0.0.1:%d/' % buf.server_port

_urlopen = urllib.request.urlopen
def routed(req, *a, **k):
    """URL situs resmi -> server statis lokal (byte asli dari repo). Selain loopback = diblokir oleh penjaga socket."""
    u = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    for b in PB.OWN_MEDIA:
        if u.startswith(b):
            nu = SITE + u[len(b):]
            if isinstance(req, urllib.request.Request):
                req = urllib.request.Request(nu, data=req.data, headers=dict(req.header_items()), method=req.get_method())
            else:
                req = nu
    return _urlopen(req, *a, **k)
urllib.request.urlopen = routed
PB.remote_cfg_ok = lambda: ((lambda c: (PB.strict_cfg_obj(c) is None, PB.strict_cfg_obj(c) or 'ok'))(json.loads(PB.read_main('data/social-autopost.json'))))
G('add', '-A', cwd=W); G('commit', '-qm', 'awal', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)

PROD = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': PB.REPO, 'GITHUB_REF': 'refs/heads/main', 'GITHUB_WORKFLOW_REF': PB.PROD_WORKFLOW_REF}
RUN = [0]


def workflow_run(gate=None):
    """meniru job autopost: plan -> commit+push rencana -> send"""
    RUN[0] += 1
    for k in list(os.environ):
        if k.startswith(('GITHUB_', 'AUTOPOST_')):
            os.environ.pop(k)
    os.environ.update(PROD, GITHUB_RUN_ID=str(5000 + RUN[0]), GITHUB_RUN_ATTEMPT='1')
    if gate:
        os.environ['AUTOPOST_SEND_GATE'] = gate
    PB.NOW = datetime.datetime.now(datetime.timezone.utc)
    rc1 = PB.main(['plan'])
    if rc1 != 0:
        return rc1, None
    G('add', '-A', 'data', cwd=W)
    if subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=W).returncode:
        G('commit', '-qm', 'Rencana autopost [run %d]' % RUN[0], cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
    rc2 = PB.main(['send'])
    G('add', '-A', 'data', cwd=W)
    if subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=W).returncode:
        G('commit', '-qm', 'Status kiriman [run %d]' % RUN[0], cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
    return rc1, rc2


def outbox():
    return json.load(open(os.path.join(W, 'data', 'buffer-outbox.json')))['items'] if os.path.exists(os.path.join(W, 'data', 'buffer-outbox.json')) else {}


# 1) seperti production sekarang: gerbang tertutup -> dry run
rc = workflow_run(gate=None)
t('production-mirror: AUTOPOST_SEND_GATE kosong -> dry run, 0 createPost, outbox tidak ditulis', not Buffer.creates and not outbox(), (rc, Buffer.creates))
rc = workflow_run(gate='open')
t('rollback-gate: nilai lama "open" -> v6 tetap dry run, 0 createPost', not Buffer.creates and not outbox(), (rc, Buffer.creates))
# 2) emergency_pause=true di main (nilai production) -> tidak ada kiriman walau gerbang uji terbuka
c = dict(CFG, emergency_pause=True); J('social-autopost.json', c); G('commit', '-qam', 'pause', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
rc = workflow_run(gate='open-guard6')
t('production-mirror: emergency_pause=true -> 0 createPost', not Buffer.creates, (rc, Buffer.creates))
J('social-autopost.json', CFG); G('commit', '-qam', 'buka uji', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
# 3) stempel QA (alat QA) lalu kirim ke Buffer TIRUAN
os.environ.pop('AUTOPOST_SEND_GATE', None)
t('stempel QA mengikat isi per platform', PB.stamp_cli(GUID) == 0)
G('commit', '-qam', 'QA stempel', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
rc = workflow_run(gate='open-guard6')
svcs = sorted(PB.svc(next(c_['service'] for c_ in (IG, XC) if c_['id'] == i['channelId'])) for i in Buffer.creates)
t('kirim uji (mock): IG + X masing-masing tepat 1 createPost, exit 0', rc == (0, 0) and svcs == ['instagram', 'twitter'], (rc, svcs))
xin = next((i for i in Buffer.creates if i['channelId'] == XC['id']), {})
t('X: link utuh di barisnya + CTA baris terakhir, <= 280', LINK in xin.get('text', '').split('\n') and xin['text'].split('\n')[-1] == CTA and len(xin['text']) <= 280, xin)
t('outbox: semua sent + post id, rencana tercatat di main sebelum mutasi', sorted(v['status'] for v in outbox().values()) == ['sent', 'sent'] and all(v.get('post_id') for v in outbox().values()))
log = subprocess.run(['git', 'log', '--format=%s', 'origin/main'], cwd=W, capture_output=True).stdout.decode()
t('git: commit "Rencana autopost" mendahului "Status kiriman"', log.index('Status kiriman') < log.index('Rencana autopost'), log)
# 4) run berikutnya: tanpa duplikat
n0 = len(Buffer.creates); rc = workflow_run(gate='open-guard6')
t('run ulang -> 0 createPost tambahan (tanpa duplikat)', len(Buffer.creates) == n0, (rc, len(Buffer.creates)))
# 5) byte poster diganti di URL yang sama setelah QA -> ditahan
open(os.path.join(W, 'social', 'cards', 'e2e.png'), 'wb').write(b'\x89PNG e2e poster v2')
s_ = json.load(open(os.path.join(W, 'data', 'buffer-sent.json'))); s_['sent'] = []; s_.pop('weekly_posts', None); s_['daily'] = {}
json.dump(s_, open(os.path.join(W, 'data', 'buffer-sent.json'), 'w'))
ob_ = json.load(open(os.path.join(W, 'data', 'buffer-outbox.json'))); ob_['items'] = {}; json.dump(ob_, open(os.path.join(W, 'data', 'buffer-outbox.json'), 'w'))
Buffer.posts.clear()
G('commit', '-qam', 'poster diganti + status direset', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
n0 = len(Buffer.creates); rc = workflow_run(gate='open-guard6')
t('byte poster berubah setelah QA (URL & caption sama) -> 0 createPost', len(Buffer.creates) == n0, (rc, len(Buffer.creates)))
# 6) AP-R5-01 lewat HTTP + git nyata (lokal): createPost null + errors, post SEBENARNYA tercipta tetapi belum tampak di daftar
os.environ.pop('AUTOPOST_SEND_GATE', None); PB.stamp_cli(GUID)
ob_ = json.load(open(os.path.join(W, 'data', 'buffer-outbox.json'))); ob_['items'] = {}; json.dump(ob_, open(os.path.join(W, 'data', 'buffer-outbox.json'), 'w'))
G('add', '-A', 'data', cwd=W); G('commit', '-qm', 'QA ulang poster v2', cwd=W); G('push', '-q', 'origin', 'HEAD:main', cwd=W)
Buffer.null_errors = Buffer.sembunyi = True; n0 = len(Buffer.creates); rc = workflow_run(gate='open-guard6')
n1 = len(Buffer.creates) - n0
t('AP-R5-01 null+errors: berhenti setelah 1 createPost, exit 2, pending tersimpan di main', n1 == 1 and rc == (0, 2) and 'pending' in [v['status'] for v in json.loads(PB.read_main('data/buffer-outbox.json'))['items'].values()], (n1, rc, [v['status'] for v in outbox().values()]))
Buffer.null_errors = False; kunci = [k for k, v in outbox().items() if v['status'] == 'pending'][:1]
for _ in range(2):
    workflow_run(gate='open-guard6')
ch = kunci[0].rsplit('|', 1)[1] if kunci else ''
t('AP-R5-01 dua run berikutnya: kiriman itu dikarantina, channel itu tetap 1 createPost', bool(kunci) and outbox()[kunci[0]]['status'] == 'quarantined' and sum(i['channelId'] == outbox()[kunci[0]]['plan']['inp']['channelId'] for i in Buffer.creates[n0:]) == 1, (kunci, {k: v['status'] for k, v in outbox().items()}, len(Buffer.creates) - n0))
Buffer.sembunyi = False; workflow_run(gate='open-guard6')
t('AP-R5-01 post muncul di daftar -> sent lewat rekonsiliasi, tanpa createPost baru untuk channel itu', bool(kunci) and outbox()[kunci[0]]['status'] == 'sent' and sum(i['channelId'] == outbox()[kunci[0]]['plan']['inp']['channelId'] for i in Buffer.creates[n0:]) == 1, {k: v['status'] for k, v in outbox().items()})
t('isolasi: semua permintaan Buffer memakai kunci tiruan', Buffer.auth == {'Bearer ' + MOCK_KEY}, Buffer.auth)
t('isolasi: tidak ada koneksi ke luar 127.0.0.1', not BLOCKED, BLOCKED)
site.shutdown(); buf.shutdown(); shutil.rmtree(g, ignore_errors=True)
ok = sum(R); print(f'\nHASIL E2E: {ok}/{len(R)} PASS'); sys.exit(0 if ok == len(R) else 1)
