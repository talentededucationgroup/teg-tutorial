"""Update data/jobs.json from the Adzuna API (daily, run by GitHub Actions).

Rules (TEG): only postings whose original date (Adzuna `created`) is within 6 months (183 days),
still returned by the source (= still listed), approved source only, short factual
fields + link (no full descriptions, photos or logos), suspicious postings held.
Secrets: ADZUNA_APP_ID, ADZUNA_APP_KEY (GitHub repository secrets; never in code).
"""
import json, os, sys, time, hashlib, datetime, urllib.request, urllib.parse, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jobs_i18n import TITLE, SCHEDULE, DISCLAIMER as DISC_I18N
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'jobs.json')
LOG = os.path.join(ROOT, 'data', 'jobs-log.json')
ALERTS = os.path.join(ROOT, 'jobs-alerts.txt')  # read by the workflow, not committed
WIB = datetime.timezone(datetime.timedelta(hours=7))
NOW = datetime.datetime.now(datetime.timezone.utc)
MAX_AGE_DAYS = 183  # pemilik TEG: boleh iklan sampai 6 bulan
STALE_HIDE_DAYS = 3  # hide if not re-verified for this many days (source failures)

CITIES = {
    'au': ['Sydney', 'Melbourne', 'Brisbane', 'Perth', 'Adelaide', 'Hobart', 'Darwin', 'Canberra', 'Gold Coast'],
    'nz': ['Auckland', 'Hamilton', 'Wellington', 'Palmerston North', 'Dunedin', 'Invercargill', 'New Plymouth'],
    'ca': ['Toronto', 'Vancouver', 'Montreal', 'Calgary', 'Ottawa', 'Halifax'],
    'gb': ['London', 'Manchester', 'Birmingham', 'Leeds', 'Edinburgh', 'Glasgow'],
    'de': ['Berlin', 'München', 'Hamburg', 'Frankfurt am Main', 'Köln'],
    'sg': ['Singapore'],
    'fr': ['Paris', 'Lyon'],
    'es': ['Madrid', 'Barcelona'],
    'ch': ['Zürich', 'Genève'],
}
# negara tambahan (18/11/2026) hanya diambil di run pagi (WIB < 12) supaya kuota gratis Adzuna aman
MORNING_ONLY = {'fr', 'es', 'ch'}
COUNTRY = {'au': ('Australia', 'AUD'), 'nz': ('New Zealand', 'NZD'), 'ca': ('Canada', 'CAD'),
           'gb': ('United Kingdom', 'GBP'), 'de': ('Germany', 'EUR'), 'sg': ('Singapore', 'SGD'),
           'fr': ('France', 'EUR'), 'es': ('Spain', 'EUR'), 'ch': ('Switzerland', 'CHF')}
# Jepang & Korea Selatan tidak didukung Adzuna API -> website menampilkan direktori portal resmi (data/directory.json)
QUERY_DE = 'Werkstudent Aushilfe Minijob Teilzeit Kellner Servicekraft Küchenhilfe Barista Verkäufer Lagerhelfer Reinigungskraft Student'
QUERY_FR = 'serveur serveuse vendeur vendeuse caissier caissière plongeur équipier employé polyvalent étudiant temps partiel baby-sitting livreur'
QUERY_ES = 'camarero camarera dependiente dependienta cajero ayudante cocina limpieza repartidor estudiante media jornada'
QUERY_CH = 'Werkstudent Aushilfe Teilzeit Servicemitarbeiter Verkäufer étudiant temps partiel serveur vendeur'
QUERY = 'casual part-time barista kitchen hand waiter waitress retail cleaner warehouse housekeeping café hospitality crew support worker'
PER_CITY = 50  # fetched per city; filtered to student-friendly roles below
STUDENT_KEYWORDS = ['barista', 'kitchen', 'cook', 'chef', 'dishwash', 'waiter', 'waitress', 'waitstaff', 'wait staff', 'food', 'hospitality',
                    'bar attendant', 'bartender', 'cafe', 'café', 'restaurant', 'crew', 'team member', 'retail', 'sales assistant',
                    'store', 'shop', 'customer service', 'cashier', 'checkout', 'cleaner', 'cleaning', 'housekeep', 'room attendant',
                    'laundry', 'warehouse', 'picker', 'packer', 'pick pack', 'storeperson', 'labourer', 'process worker',
                    'delivery', 'courier', 'driver', 'support worker', 'aged care', 'disability support', 'personal care',
                    'childcare', 'early childhood', 'educator', 'tutor', 'receptionist', 'admin assistant', 'administration assistant',
                    'data entry', 'casual', 'part time', 'part-time', 'student',
                    'werkstudent', 'aushilfe', 'minijob', 'teilzeit', 'kellner', 'servicekraft', 'küche', 'kuche', 'verkäufer',
                    'verkauf', 'kasse', 'lager', 'kommission', 'reinigung', 'fahrer', 'zusteller', 'studentische',
                    'serveur', 'serveuse', 'vendeur', 'vendeuse', 'caissier', 'caissière', 'plongeur', 'équipier', 'polyvalent', 'étudiant', 'temps partiel', 'livreur', 'baby-sitt', 'serveur',
                    'camarer', 'dependient', 'cajer', 'ayudante', 'limpieza', 'repartidor', 'estudiante', 'media jornada', 'servicemitarbeit']
EXCLUDE_KEYWORDS = ['senior', 'manager', 'director', 'head of', 'lead ', 'principal', 'consultant', 'psychiatrist', 'doctor',
                    'registrar', 'specialist', 'engineer', 'lawyer', 'solicitor', 'accountant', 'planner', 'executive', 'officer',
                    'registered nurse', 'surgeon', 'physician', 'apprentice', 'therapist', 'teacher', 'locum', 'psycholog', 'citizen', 'pr only', 'permanent resident',
                    'leiter', 'leitung', 'ingenieur', 'arzt', 'responsable', 'directeur', 'ingénieur', 'jefe', 'gerente', 'director de', 'singaporean only', 'singapore citizen']
SUSPICIOUS = ['upfront fee', 'registration fee', 'pay a fee', 'pay to apply', 'training fee', 'deposit required', 'telegram',
              'whatsapp only', 'bitcoin', 'crypto', 'western union', 'gift card', 'processing fee', 'send your passport',
              'bank details to apply', 'cash in hand guaranteed']
LANGS = ('en', 'th', 'vi', 'zh', 'ja', 'ko', 'km', 'fr', 'pt', 'es', 'de', 'it', 'nl', 'ru')


# pemilik 29/11/2026 (opsi 5): disclaimer bukan agen penyalur kerja, di depan semua bahasa
DISC_PREFIX = {"id": "Talented Education Group bukan agen penyalur tenaga kerja dan tidak memproses lamaran kerja. Bekerja di luar negeri hanya sesuai hak kerja visa masing-masing.", "en": "Talented Education Group is not a recruitment or job placement agency and does not process job applications. Working overseas is only allowed within your visa's work rights.", "th": "Talented Education Group ไม่ใช่บริษัทจัดหางานและไม่ดำเนินการสมัครงาน การทำงานในต่างประเทศทำได้เฉพาะตามสิทธิ์การทำงานของวีซ่าแต่ละประเภทเท่านั้น", "vi": "Talented Education Group không phải công ty tuyển dụng hay môi giới việc làm và không xử lý hồ sơ xin việc. Làm việc ở nước ngoài chỉ được phép trong phạm vi quyền lao động của visa.", "zh": "Talented Education Group 不是招聘或劳务派遣机构，也不处理求职申请。在海外工作只能在签证允许的工作权限内进行。", "ja": "Talented Education Group は人材紹介・職業斡旋業者ではなく、求人応募の手続きも行いません。海外での就労はビザの就労条件の範囲内でのみ可能です。", "ko": "Talented Education Group은 인력 송출·취업 알선 업체가 아니며 취업 지원서를 처리하지 않습니다. 해외 취업은 비자의 근로 허용 범위 안에서만 가능합니다.", "km": "Talented Education Group មិនមែនជាភ្នាក់ងារជ្រើសរើស ឬបញ្ជូនកម្មករទេ ហើយមិនដំណើរការពាក្យសុំការងារទេ។ ការធ្វើការនៅបរទេសអនុញ្ញាតតែក្នុងសិទ្ធិការងាររបស់ទិដ្ឋាការប៉ុណ្ណោះ។", "fr": "Talented Education Group n'est pas une agence de recrutement ou de placement et ne traite pas les candidatures. Travailler à l'étranger n'est possible que dans la limite des droits de travail de votre visa.", "pt": "A Talented Education Group não é agência de recrutamento ou colocação e não processa candidaturas de emprego. Trabalhar no exterior só é permitido dentro dos direitos de trabalho do seu visto.", "es": "Talented Education Group no es una agencia de reclutamiento ni de colocación y no tramita solicitudes de empleo. Trabajar en el extranjero solo está permitido dentro de los derechos laborales de tu visado.", "de": "Talented Education Group ist keine Personal- oder Arbeitsvermittlung und bearbeitet keine Bewerbungen. Arbeiten im Ausland ist nur im Rahmen der Arbeitsrechte Ihres Visums erlaubt.", "it": "Talented Education Group non è un'agenzia di reclutamento o collocamento e non gestisce candidature di lavoro. Lavorare all'estero è consentito solo entro i diritti di lavoro del proprio visto.", "nl": "Talented Education Group is geen wervings- of uitzendbureau en verwerkt geen sollicitaties. Werken in het buitenland mag alleen binnen de werkrechten van je visum.", "ru": "Talented Education Group не является кадровым агентством или агентством по трудоустройству и не обрабатывает заявки на работу. Работать за рубежом можно только в рамках трудовых прав вашей визы."}

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Accept': 'application/json',
                                                                              'User-Agent': 'TEG-student-site/1.0'}), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 429:  # client/auth error: no point retrying
                raise
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def err_info(e):
    # short, secret-free description of an error (HTTP code + first part of the API's error message)
    if isinstance(e, urllib.error.HTTPError):
        msg = ''
        try:
            msg = e.read(300).decode('utf-8', 'replace')
        except Exception:
            pass
        for v in (os.environ.get('ADZUNA_APP_ID') or '', os.environ.get('ADZUNA_APP_KEY') or ''):
            if v:
                msg = msg.replace(v, '***')
        return f'HTTP {e.code} {msg[:200]}'.strip()
    return type(e).__name__


def parse_date(s):
    try:
        return datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except Exception:
        return None


def load(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def transform(r, cc, city):
    country, cur = COUNTRY[cc]
    created = parse_date(r.get('created') or '')
    title = (r.get('title') or '').strip()
    company = ((r.get('company') or {}).get('display_name') or '').strip()
    desc = (r.get('description') or '').lower()
    pay = 'tidak dicantumkan'
    if str(r.get('salary_is_predicted', '0')) == '0' and (r.get('salary_min') or r.get('salary_max')):
        lo, hi = r.get('salary_min'), r.get('salary_max')
        pay = f"{cur} {lo:,.0f}" + (f" - {hi:,.0f}" if hi and hi != lo else '') + ' (satuan sesuai iklan asli)'
    jt = {'part_time': 'Part-time', 'full_time': 'Full-time'}.get(r.get('contract_time') or '', 'tidak dicantumkan')
    ct = {'permanent': 'Permanent', 'contract': 'Contract/Casual'}.get(r.get('contract_type') or '', '')
    item = {
        'id': hashlib.sha1(('adzuna:' + str(r.get('id'))).encode()).hexdigest()[:16],
        'source_id': 'adzuna', 'source_name': 'Jobs by Adzuna', 'external': True,
        'position': title or 'tidak dicantumkan', 'company': company or 'tidak dicantumkan',
        'country': country, 'country_code': cc.upper(), 'city': city, 'location': ((r.get('location') or {}).get('display_name') or city),
        'job_type': ', '.join(x for x in (jt, ct) if x), 'hours': 'tidak dicantumkan', 'pay': pay,
        'category': ((r.get('category') or {}).get('label') or ''),
        'requirements': 'lihat iklan asli', 'how_to_apply': 'Lamar di situs asli (link)',
        'link': r.get('redirect_url') or '',
        'posted_date': created.astimezone(WIB).date().isoformat() if created else '',
        'closing_date': 'tidak dicantumkan',
        'fetched_at': NOW.astimezone(WIB).isoformat(timespec='seconds'),
        'last_verified': NOW.astimezone(WIB).isoformat(timespec='seconds'),
        'verification_status': 'Pemeriksaan otomatis',
        'verification_checks': ['Sumber disetujui admin (Adzuna API resmi)', 'Tanggal posting asli dari sumber',
                                'Masih tercantum di sumber pada tanggal cek', 'Tidak ditemukan kata kunci indikasi penipuan'],
        'visa_note': 'Cek hak kerja di visa kamu sebelum melamar.',
        'visa_note_en': 'Check the work rights on your visa before applying.',
        'verification_status_en': 'Automated checks',
        'verification_checks_en': ['Admin-approved source (official Adzuna API)', 'Original posting date from the source',
                                   'Still listed at the source on the check date', 'No fraud-indicator keywords found'],
    }
    if pay == 'tidak dicantumkan': item['pay_en'] = 'not stated'
    else: item['pay_en'] = pay.replace('(satuan sesuai iklan asli)', '(unit as in the original ad)')
    reasons = []
    if not created:
        reasons.append('tanggal posting asli tidak ada')
    elif (NOW - created).days > MAX_AGE_DAYS:
        reasons.append('lebih dari 6 bulan')
    if not item['link'].startswith('https://'):
        reasons.append('link tidak valid')
    hits = [k for k in SUSPICIOUS if k in desc or k in title.lower()]
    if hits:
        reasons.append('indikasi penipuan: ' + ', '.join(hits))
    return item, reasons


def main():
    app_id, app_key = os.environ.get('ADZUNA_APP_ID'), os.environ.get('ADZUNA_APP_KEY')
    if not app_id or not app_key:
        print('Lewati: secret ADZUNA_APP_ID / ADZUNA_APP_KEY belum diisi (jobs.json tidak diubah)'); sys.exit(0)
    prev = load(OUT, {})
    # keep multilingual fixed texts (title_xx, disclaimer_xx, schedule_xx, labels_xx, item_text) across runs
    keep = {k: v for k, v in prev.items() if k == 'item_text' or (k.rsplit('_', 1)[-1] in LANGS and k.rsplit('_', 1)[0] == 'labels')}
    prev_items = {i['id']: i for i in prev.get('items', [])}
    items, held, failed, ok_cities, alerts = {}, [], [], set(), []
    morning = NOW.astimezone(WIB).hour < 12
    skipped = set()
    for cc, cities in CITIES.items():
        if cc in MORNING_ONLY and not morning:
            skipped.update(cities)
            continue
        for city in cities:
            q = urllib.parse.urlencode({'app_id': app_id, 'app_key': app_key, 'results_per_page': PER_CITY, 'where': city,
                                        'what_or': {'de': QUERY_DE, 'fr': QUERY_FR, 'es': QUERY_ES, 'ch': QUERY_CH}.get(cc, QUERY), 'max_days_old': MAX_AGE_DAYS, 'sort_by': 'date', 'content-type': 'application/json'})
            try:
                data = get(f'https://api.adzuna.com/v1/api/jobs/{cc}/search/1?{q}')
                ok_cities.add(city)
            except Exception as e:
                info = err_info(e)
                print(f'Gagal {city}: {info}')
                failed.append({'city': city, 'error': info})
                if info.startswith('HTTP 401') or info.startswith('HTTP 403'):
                    alerts.append('Kunci API ditolak (401/403): cek secret ADZUNA_APP_ID & ADZUNA_APP_KEY dan status akun Adzuna.')
                    break
                continue
            kept = 0
            for r in data.get('results', []):
                t = (r.get('title') or '').lower()
                if not any(k in t for k in STUDENT_KEYWORDS) or any(k in t for k in EXCLUDE_KEYWORDS):
                    continue
                if kept >= 15:
                    break
                it, reasons = transform(r, cc, city)
                if it['id'] in items:
                    continue
                if reasons:
                    held.append({'id': it['id'], 'position': it['position'], 'company': it['company'], 'city': city,
                                 'posted_date': it['posted_date'], 'reason': '; '.join(reasons)})
                    if any(x.startswith('indikasi') for x in reasons):
                        alerts.append(f"Indikasi penipuan ditahan: {it['position']} - {it['company']} ({city})")
                    continue
                old = prev_items.get(it['id'])
                if old and old.get('posted_date'):
                    it['posted_date'] = old['posted_date']  # never refresh the original posting date
                    it['fetched_at'] = old.get('fetched_at', it['fetched_at'])
                items[it['id']] = it
                kept += 1
            time.sleep(3)  # batas per menit Adzuna
    # cities whose source check failed: keep previous items without refreshing last_verified; hide if stale
    for pid, old in prev_items.items():
        if pid in items or old.get('city') in ok_cities:
            continue
        if old.get('city') in skipped:  # not scheduled this run: keep as-is (still fresh from the morning run)
            if (NOW.date() - datetime.date.fromisoformat(old['posted_date'])).days <= MAX_AGE_DAYS:
                items[pid] = old
            continue
        lv = parse_date(old.get('last_verified', ''))
        if lv and (NOW - lv).days < STALE_HIDE_DAYS and (NOW.date() - datetime.date.fromisoformat(old['posted_date'])).days <= MAX_AGE_DAYS:
            old['verification_status'] = 'Belum berhasil diperiksa ulang'
            old['verification_status_en'] = 'Re-check not successful yet'
            items[pid] = old
    if failed:
        alerts.append('Sumber gagal diperiksa untuk kota: ' + ', '.join(f['city'] for f in failed))
    total_cities = sum(len(v) for v in CITIES.values()) - len(skipped)
    if len(failed) == total_cities or (failed and not ok_cities):
        print('ERROR: semua permintaan ke sumber gagal - data lama dipertahankan')
        write_log({'time': NOW.astimezone(WIB).isoformat(timespec='seconds'), 'result': 'gagal', 'failed': failed})
        with open(ALERTS, 'w', encoding='utf-8') as f: f.write('\n'.join(alerts))
        sys.exit(1)
    out = {'title': TITLE['id'], 'source': 'Jobs by Adzuna (https://www.adzuna.com)',
           'attribution': 'Jobs by Adzuna', 'schedule': SCHEDULE['id'],
           'countries': [v[0] for v in COUNTRY.values()],
           'updated_at': NOW.astimezone(WIB).isoformat(timespec='seconds'), 'posting_window_days': MAX_AGE_DAYS,
           'disclaimer': DISC_PREFIX['id'] + ' ' + DISC_I18N['id'],
           'labels_en': {'tidak dicantumkan': 'not stated', 'lihat iklan asli': 'see original ad',
                         'Lamar di situs asli (link)': 'Apply on the original site (link)'},
           'count': len(items),
           'items': sorted(items.values(), key=lambda i: (i['country'], i['city'], i['posted_date']), reverse=False),
           'held_for_review': held}
    for lg in LANGS:
        out['title_' + lg], out['schedule_' + lg], out['disclaimer_' + lg] = TITLE[lg], SCHEDULE[lg], DISC_PREFIX.get(lg, DISC_PREFIX['en']) + ' ' + DISC_I18N[lg]
    for k, v in keep.items():
        out.setdefault(k, v)
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    json.load(open(tmp, encoding='utf-8'))
    os.replace(tmp, OUT)
    write_log({'time': out['updated_at'], 'result': 'berhasil', 'published': len(items), 'held': len(held), 'failed': failed,
               'added': len(set(items) - set(prev_items)), 'removed': len(set(prev_items) - set(items))})
    if alerts:
        with open(ALERTS, 'w', encoding='utf-8') as f: f.write('\n'.join(alerts))
    print(f'OK: {len(items)} lowongan, {len(held)} ditahan, {len(failed)} kota gagal')


def write_log(entry):
    log = load(LOG, {'runs': []})
    log['runs'] = ([entry] + log.get('runs', []))[:90]
    with open(LOG, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
