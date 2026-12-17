"""AQ-040 r5+r6: uji mutan untuk post_to_buffer.py - setiap lapis pengaman dicabut satu per satu; suite guard WAJIB gagal.
Mengubah scripts/post_to_buffer.py SEMENTARA dan selalu memulihkannya (finally). Jaringan luar diblokir di proses uji.
Jalankan: python3 tests/run_mutants_autopost.py"""
import subprocess, sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); P = os.path.join(ROOT, 'scripts/post_to_buffer.py')
NONET = ("import socket,sys,runpy\n"
         "def _deny(self, addr): raise OSError('jaringan diblokir dalam uji mutan')\n"
         "socket.socket.connect = _deny\n"
         "sys.argv=['t']; runpy.run_path('tests/test_post_to_buffer_guard.py', run_name='__main__')")
orig = open(P).read()
M = [
 ('approval_sha tanpa judul', '"title": title, "link": link,', '"link": link,'),
 ('approval_sha tanpa link & link kanonik', '"title": title, "link": link,\n                    "link_canonical": canonical_link(link),', '"title": title,'),
 ('approval_sha tanpa hash media', '"media_sha256": media_sha, "license": lic', '"license": lic'),
 ('approval_sha tanpa hak/lisensi', '"media_sha256": media_sha, "license": lic', '"media_sha256": media_sha'),
 ('media_shas hanya aset pertama', "    out = [getter(u) for u in us]", "    out = [getter(u) for u in us[:1]]"),
 ('preflight QA dari checkout lokal', "rv = (snap['data/social-review.json'].get('items') or {}).get(guid)", "rv = (load(REVIEW_P, {}).get('items') or {}).get(guid)"),
 ('preflight log render/lisensi dari checkout', "log_items = snap['data/social-log.json']['items']", "log_items = load(os.path.join(ROOT, 'data', 'social-log.json'), {})['items']"),
 ('preflight tanpa cek feed main', "    if len(cur) != 1 or any(cur[0][x] != it['item'].get(x) for x in ('title', 'link', 'text', 'media')):\n        return 'hold', 'isi feed berubah/hilang sejak rencana'", "    pass"),
 ('preflight tanpa identitas kode', "    if any(running.get(p_) != snap['code'].get(p_) or not running.get(p_) for p_ in MAIN_CODE):", "    if False:"),
 ('preflight tanpa cek run bersaing', "            return 'hold', 'run_bersaing: konten identik di outbox main (' + str(o2.get('status')) + ')'", "            pass"),
 ('kuota tanpa outbox main', "(outbox_main.get('items') or {}, UNCERTAIN)", "({}, UNCERTAIN)"),
 ('kuota tanpa pembukuan main', "    b = (sent_main.get('daily') or {}).get(today) or {}", "    b = {}"),
 ('tanpa cek ulang revisi main', "        if rev2 != rev:", "        if False:"),
 ('media main = checkout', "ms = media_shas(it['inp'], lambda u: main_media_sha(u, rev))", "ms = media_shas(it['inp'], local_sha)"),
 ('tanpa unduh situs saat kirim', "if not ms or media_shas(it['inp'], live_sha) != ms:", "if not ms:"),
 ('kebijakan hanya terhadap sent lokal', "    for sn in (sent, sent_main):", "    for sn in (sent,):"),
 ('persetujuan dari checkout', "approvals = snap['data/social-approvals.json']['approved']", "approvals = load(os.path.join(ROOT, 'data', 'social-approvals.json'), {})['approved']"),
 ('qa_issue tanpa cek link X utuh', "        return 'link_x_tidak_utuh'", "        pass"),
 ('qa_issue tanpa link kanonik', "        return 'link_tidak_kanonik'", "        pass"),
 ('gerbang menerima open lama', "!= SEND_GATE_VALUE:", "not in (SEND_GATE_VALUE, 'open'):"),
 ('x_text memotong link (perilaku r4b)', "    if room < 20:\n        return ''", "    if room < 20:\n        return (t + tail)[-280:]"),
 ('r6: RuntimeError gql diteruskan (perilaku r5)', "    except Ambiguous:\n        raise\n    except Exception as e:  # termasuk", "    except (Ambiguous, RuntimeError):\n        raise\n    except Exception as e:  # termasuk"),
 ('r6: pesan tanpa tipe dianggap ditolak pasti (perilaku r5)', "        if 'post' not in r and isinstance(tipe, str) and tipe in DEFINITE_REJECT and (pesan is None or isinstance(pesan, str)):", "        if 'post' not in r and pesan:"),
 ('r6: daftar tipe penolakan diisi tanpa bukti', "DEFINITE_REJECT = frozenset()", "DEFINITE_REJECT = frozenset({'InvalidInputError'})"),
 ('r6: post id kosong diterima', "        if isinstance(pid, str) and pid.strip():", "        if pid is not None:"),
 ('r7: galat bentuk jawaban tidak ditangkap (perilaku r6)', "    except Exception as e:  # termasuk RuntimeError gql", "    except RuntimeError as e:  # termasuk RuntimeError gql"),
 ('r7: tipe bukan teks diperiksa ke daftar dan crash diteruskan sebagai penolakan', "        raise Ambiguous('tidak pasti: ' + redact(e)[:160])\n    raise RuntimeError(tolak)", "        raise RuntimeError('ditolak: ' + redact(e)[:160])\n    raise RuntimeError(tolak)"),
 ('r7: bentuk post aneh pada tipe terdaftar dianggap ditolak', "        if 'post' not in r and isinstance(tipe, str)", "        if isinstance(tipe, str)"),
 ('r7: message bukan teks pada tipe terdaftar dianggap ditolak', " and (pesan is None or isinstance(pesan, str)):", ":"),
]
res = []
for name, a, b in M:
    if orig.count(a) != 1:
        res.append((name, 'POLA TIDAK DITEMUKAN %d' % orig.count(a))); continue
    open(P, 'w').write(orig.replace(a, b))
    try:
        r = subprocess.run([sys.executable, '-c', NONET],
                           cwd=ROOT, capture_output=True, timeout=900)
        out = r.stdout.decode(errors='replace')
        fails = [l for l in out.split('\n') if l.startswith('FAIL ')]
        res.append((name, 'TERTANGKAP (%d uji gagal)' % len(fails) if (r.returncode != 0) else 'LOLOS (mutan selamat!)', fails[:2]))
    finally:
        open(P, 'w').write(orig)
for x in res: print(x)
n = sum('TERTANGKAP' in x[1] for x in res)
print('TERTANGKAP %d/%d' % (n, len(res)))
assert open(P).read() == orig, 'sumber tidak pulih!'
sys.exit(0 if n == len(res) else 1)
