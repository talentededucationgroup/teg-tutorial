"""AI73-03 (audit 17/12/2026): caption tidak memotong kalimat, terutama ketentuan hukum. Butuh TEG_CONFIDENTIAL_TERMS_FILE.
Jalankan: python3 tests/test_caption_kalimat.py"""
import json, os, re, sys
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(R, 'scripts'))
import build_updates as B
from secret_terms import available
assert available(), 'daftar istilah rahasia wajib ada (tanpa itu tautan sumber hilang)'
n = 0


def ok(c, m):
    global n
    assert c, m
    n += 1


M = 'Baca sumber resmi.'
law = 'Izin 5 tahun berlaku bila gaji cukup ' + 'dan syarat lain terpenuhi ' * 40 + 'kecuali pemegang izin lama.'
ok(len(law) > 800 and B.whole_sentences(law, 800, M) == M, 'kalimat pertama terlalu panjang: hanya petunjuk')
ok(B.whole_sentences('Boleh kerja. ' + law, 800, M) == 'Boleh kerja. ' + M, 'kalimat panjang kedua dibuang utuh + petunjuk')
ok(B.whole_sentences('Pendek saja.', 800, M) == 'Pendek saja.', 'teks muat tidak berubah')
ok(B.whole_sentences('', 800, M) == '' and B.whole_sentences(None, 800, M) == '', 'kosong')
ok(B.whole_sentences('x' * 900, 800, M) == M, 'tanpa tanda baca')
a, b = 'A' * 40 + '.', 'B' * 40 + '.'
ok(B.whole_sentences(a + ' ' + b, len(a) + 1 + len(M), M) == a + ' ' + M, 'pas di batas')
ok(B.whole_sentences(a + ' ' + b, len(a) + len(M), M) == M, 'petunjuk ikut dihitung dalam batas')
for t in ('Syarat a.l. IELTS 6.5 dan dana.', 'Berlaku s.d. 31 Des. 2026 untuk umum.', 'Lihat No. 12 dan Jl. Sudirman.', 'Dr. Smith vs. J. R. Tolkien.',
          'Mis. IELTS 6.0.', 'Biaya GBP 50.271 per tahun.', 'Bebas (lihat SW 21.3. Pengecualian berlaku) sampai selesai.', 'Ada e.g. Table 3 and U.K. rules.', 'Lihat hlm. tiga dan bayar.'):
    ok(B.split_sentences(t) == [t], t)
ok(B.split_sentences('Satu selesai. Dua "kutip." Tiga? Empat!') == ['Satu selesai.', 'Dua "kutip."', 'Tiga?', 'Empat!'], 'akhir kalimat biasa')


def item(**k):
    return {'id': 'news:uji', 'kind': 'news', 'country': 'GB', 'title': {'id': 'Uji'}, 'source': 'https://www.gov.uk/x', **k}


c = B.caption(item(facts={'summary': law}), 'Uji')
ok('Izin 5 tahun' not in c and 'baca lengkap di sumber resmi pemerintah' in c and 'https://www.gov.uk/x' in c and '...' not in c, 'berita: aturan panjang tidak dipotong')

# data nyata
d = json.load(open(os.path.join(R, 'data/updates.json'), encoding='utf-8'))
news = {'news:' + i['id']: i for i in json.load(open(os.path.join(R, 'data/news.json'), encoding='utf-8'))['items']}
for e in d['items']:
    if e['id'] in news:                                    # workflow menyalin ringkasan terbaru dari news.json
        e = {**e, 'facts': {'summary': news[e['id']]['summary']['id']}}
    c = B.caption(e, e['title']['id'])
    ok(len(c) <= 2200, f"{e['id']} {len(c)} > batas Instagram")
    for l in c.split('\n'):
        if l[:1] in '✅📝💰🗣🎓':
            ok(not l.endswith('...'), e['id'])
    if 'Selengkapnya di ketentuan resmi.' in c:
        ok('Ketentuan resmi beasiswa: https://' in c, e['id'] + ' petunjuk tanpa tautan')

# HC 791: salah baca yang ditemukan auditor (AI73-01) tidak boleh ada di bahasa mana pun
hc = news['news:gb-hc791-settlement-10-years-2027-01-27']
ok(len(hc['summary']) == 15, '15 bahasa')
for l, s in hc['summary'].items():
    ok(not re.search(r'(?<!\d)28(?!\d)', s) and 'RQF' not in s, l + ': aturan 28 hari / semua RQF 6')
    ok(re.search(r'50[.,\s\u00a0]271', s) and 'going rate' in s and 'GOV.UK' in s and 'Student' in s, l + ': syarat going rate')
e = item(id='news:' + hc['id'], facts={'summary': hc['summary']['id']}, source=hc['links'][0]['url'])
c = B.caption(e, hc['title']['id'])
ok(hc['summary']['id'] in c and hc['links'][0]['url'] in c and len(c) <= 2200, 'caption HC 791 utuh')
print(f'LULUS {n}/{n}')
