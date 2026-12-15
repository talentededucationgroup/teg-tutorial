"""OA-27 (15/12/2026): foto menyesatkan tidak boleh dipilih untuk poster beasiswa/promo/trust.
Jalankan: python3 tests/test_oa27_photo_rules.py  (tanpa jaringan)
- foto kampus luar negeri (campus_country, mis. Eugene/Oregon AS) tidak dipakai untuk konten Australia/NZ;
- foto eksklusif provider (KOI) tidak dipakai di library umum/topik;
- foto banner berangka (nama file / tag text_banner) tidak dipakai untuk beasiswa/promo/trust;
- poster trust ('trust:...') memilih foto sebagai jenis 'trust'."""
import json, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
import social_photos as SP

fails = []


def check(cond, msg):
    print(('OK   ' if cond else 'GAGAL ') + msg)
    if not cond:
        fails.append(msg)


names = lambda fs: sorted(os.path.basename(f) for f in fs)

# 1) data asli repo: tidak ada foto kampus AS/HU/JP di poster Australia
for lib in ('topic-school', 'topic-policy', 'topic-fees'):
    cj = json.load(open(os.path.join(SP.ROOT, 'social', 'library', lib, 'credits.json'), encoding='utf-8'))
    for kind in ('scholarship', 'promo', 'trust', 'news'):
        got = names(SP.library_files(lib, 'AU', kind))
        bad = [f for f in got if (cj.get(f) or {}).get('campus_country') not in (None, 'AU')]
        check(not bad, f'{lib} AU/{kind}: tanpa foto kampus luar negeri {bad}')
    eug = [f for f, m in cj.items() if 'Eugene' in (m.get('credit') or '')]
    for f in eug:
        check((cj[f].get('campus_country') == 'US'), f'{lib}/{f} (Eugene, AS) bertag campus_country=US')
        check(f not in names(SP.library_files(lib, 'ANY', 'trust')), f'{lib}/{f} tidak dipakai untuk trust ANY')
check('6.jpg' in names(SP.library_files('topic-school', 'US', 'scholarship')), 'topic-school/6.jpg tetap boleh untuk konten AS')

# 2) library sementara: aturan exclusive + banner
tmp = tempfile.mkdtemp()
root0 = SP.ROOT
try:
    SP.ROOT = tmp
    d = os.path.join(tmp, 'social', 'library', 'talented-umum')
    os.makedirs(d)
    for f in ('seminar.jpg', 'kings-banner-scholarships-up-to-5000.jpg', 'booth.jpg', 'koi-leader.jpg'):
        open(os.path.join(d, f), 'wb').write(b'x')
    json.dump({'booth.jpg': {'text_banner': True}, 'koi-leader.jpg': {'exclusive': "King's Own Institute"}},
              open(os.path.join(d, 'credits.json'), 'w'))
    sch = names(SP.library_files('talented-umum', 'AU', 'scholarship'))
    check(sch == ['seminar.jpg'], f'talented-umum beasiswa AU hanya foto netral: {sch}')
    nws = names(SP.library_files('talented-umum', 'AU', 'news'))
    check('kings-banner-scholarships-up-to-5000.jpg' in nws and 'booth.jpg' in nws and 'koi-leader.jpg' not in nws,
          f'berita boleh foto banner, foto eksklusif KOI tetap keluar: {nws}')
finally:
    SP.ROOT = root0
    shutil.rmtree(tmp, ignore_errors=True)

# 3) make_card memakai jenis 'trust' untuk poster trust
src = open(os.path.join(SP.ROOT, 'scripts', 'make_social_cards.py'), encoding='utf-8').read()
check("pk = 'trust' if str(key).startswith('trust:') else kind" in src, "make_card: poster trust memilih foto sebagai 'trust'")
check("get_photo(country or 'ANY', key, 'Talented Umum', pk)" in src, 'make_card: foto Talented Umum lewat aturan OA-27')

print('\n' + ('SEMUA LOLOS' if not fails else f'{len(fails)} GAGAL'))
sys.exit(1 if fails else 0)
