#!/usr/bin/env python3
"""AQ-040 r5 (AP-R4B-03): analisis statis - job mana yang bisa mengambil secret Buffer, sekarang dan di SELURUH riwayat git.
Tanpa jaringan, tanpa token, tidak mengubah apa pun.

  python3 scripts/check_workflow_secrets.py                  -> cek workflow di pohon kerja (exit 1 bila ada pelanggaran)
  python3 scripts/check_workflow_secrets.py --history [DIR]  -> semua versi workflow di semua ref git (rollback/cabang lama)

Aturan pohon kerja: setiap job yang menyebut secrets.BUFFER_* WAJIB `environment: autopost-production` DAN `if` memuat
refs/heads/main; `toJSON(secrets)` / `secrets[...]` dilarang (membocorkan semua secret).
Mode riwayat mengklasifikasi setiap job lama yang menyebut secret Buffer:
  A  tanpa environment      -> hanya bisa membaca secret REPO BUFFER_API_KEY (dihapus pemilik 16/12 23:03, #9/7777221927)
  B  environment, skrip tanpa gerbang 'open' -> butuh perhatian (dilaporkan)
  C  environment, skrip lama menuntut AUTOPOST_SEND_GATE == 'open' -> tertolak selama gerbang bernilai 'open-guard5'/tertutup
  D  kandidat v5 (menuntut 'open-guard5')
  M  workflow manual lain ber-environment (mis. buffer-drafts-cleanup.yml: workflow_dispatch di main, tidak membuat post)
"""
import json, os, re, subprocess, sys

SECRET_RE = re.compile(r'secrets\.(BUFFER_API_KEY\w*)')
DYNAMIC_RE = re.compile(r'toJSON\(\s*secrets\s*\)|secrets\s*\[')
ENV_NAME = 'autopost-production'


def _yaml(text):
    import yaml
    try:
        return yaml.safe_load(text) or {}
    except Exception as e:
        return {'__error__': type(e).__name__}


def analyze_text(text, name='?'):
    """-> (jobs, violations). jobs: job yang menyebut secret Buffer; violations: alasan per job/berkas."""
    jobs, viol = [], []
    if DYNAMIC_RE.search(text or ''):
        viol.append(f'{name}: akses secret dinamis (toJSON(secrets)/secrets[..])')
    w = _yaml(text)
    if '__error__' in w:
        if SECRET_RE.search(text or ''):
            viol.append(f'{name}: YAML tidak terbaca tetapi menyebut secret Buffer')
        return jobs, viol
    for jn, j in (w.get('jobs') or {}).items():
        blob = json.dumps(j, ensure_ascii=False)
        names = sorted(set(SECRET_RE.findall(blob)))
        if not names:
            continue
        env = j.get('environment')
        env = env.get('name') if isinstance(env, dict) else env
        cond = str(j.get('if') or '')
        rec = {'file': name, 'job': jn, 'secrets': names, 'environment': env, 'if': cond}
        jobs.append(rec)
        if env != ENV_NAME:
            viol.append(f'{name}:{jn}: secret Buffer tanpa environment {ENV_NAME}')
        if 'refs/heads/main' not in cond:
            viol.append(f'{name}:{jn}: secret Buffer tanpa syarat if ref main')
    return jobs, viol


def analyze_dir(d):
    jobs, viol = [], []
    for f in sorted(os.listdir(d)):
        if f.endswith(('.yml', '.yaml')):
            j, v = analyze_text(open(os.path.join(d, f), encoding='utf-8').read(), f)
            jobs += j; viol += v
    return {'jobs': jobs, 'violations': viol}


def _git(root, *a):
    return subprocess.run(['git', *a], cwd=root, check=True, capture_output=True, timeout=120).stdout.decode('utf-8', 'replace')


def gate_class(script):
    """klasifikasi gerbang kirim di post_to_buffer.py pada commit itu"""
    if script is None:
        return 'skrip tidak ada'
    if "SEND_GATE_VALUE = 'open-guard5'" in script:
        return 'D'
    if re.search(r"AUTOPOST_SEND_GATE'\)\s*!=\s*'open'", script):
        return 'C'
    return 'B'


def history(root):
    revs = _git(root, 'rev-list', '--all', '--', '.github/workflows').split()
    rows, seen = [], set()
    for rv in revs:
        files = [f for f in _git(root, 'ls-tree', '--name-only', rv, '.github/workflows/').split('\n') if f.endswith(('.yml', '.yaml'))]
        try:
            script = _git(root, 'show', f'{rv}:scripts/post_to_buffer.py')
        except subprocess.CalledProcessError:
            script = None
        for f in files:
            jobs, viol = analyze_text(_git(root, 'show', f'{rv}:{f}'), os.path.basename(f))
            for j in jobs:
                cls = 'A' if j['environment'] != ENV_NAME else (gate_class(script) if os.path.basename(f) == 'updates-feed.yml' else 'M')
                sig = (os.path.basename(f), j['job'], j['environment'], tuple(j['secrets']), cls)
                if sig in seen:
                    continue
                seen.add(sig)
                rows.append(dict(j, commit=rv[:10], kelas=cls))
    return rows


def main(argv):
    if argv and argv[0] == '--history':
        root = argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        rows = history(root)
        for r in rows:
            print(f"{r['kelas']}  {r['commit']}  {r['file']}:{r['job']}  env={r['environment']}  secret={','.join(r['secrets'])}")
        risky = [r for r in rows if r['kelas'] == 'B']
        print(f'\nRINGKASAN: {len(rows)} varian job ber-secret Buffer; A={sum(r["kelas"] == "A" for r in rows)} '
              f'B={len(risky)} C={sum(r["kelas"] == "C" for r in rows)} D={sum(r["kelas"] == "D" for r in rows)} M={sum(r["kelas"] == "M" for r in rows)}')
        return 1 if risky else 0
    d = argv[0] if argv else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.github', 'workflows')
    res = analyze_dir(d)
    for j in res['jobs']:
        print(f"job {j['file']}:{j['job']} secrets={j['secrets']} environment={j['environment']} if={j['if']}")
    for v in res['violations']:
        print('PELANGGARAN', v)
    print('LULUS' if not res['violations'] else 'GAGAL')
    return 0 if not res['violations'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
