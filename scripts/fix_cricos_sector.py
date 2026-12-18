#!/usr/bin/env python3
"""Betulkan label sektor pada data CRICOS yang sudah terbit tanpa ekspor mentah (18/12/2026).
Aturan sama dengan sector() di build_cricos.py: Diploma/Advanced Diploma tanpa kode nasional VET = Higher Education.
Hanya `sector` (kursus), urutan kursus, dan `sectors` (provider) yang berubah. Aman diulang.
Pakai: python3 scripts/fix_cricos_sector.py [folder data]"""
import json, os, sys


def fix(c):
    if c['sector'] == 'VET' and c['level'] in ('Diploma', 'Advanced Diploma') and not (c.get('vet_code') or '').strip():
        return {**c, 'sector': 'Higher Education'}
    return c


def main(data):
    p = os.path.join(data, 'cricos.json'); raw = open(p, encoding='utf-8').read(); idx = json.loads(raw)
    files = courses = provs = 0
    for P in idx['providers']:
        f = os.path.join(data, 'cricos', P['code'] + '.json'); d = json.load(open(f, encoding='utf-8'))
        new = [fix(c) for c in d['courses']]; n = sum(a != b for a, b in zip(new, d['courses']))
        if not n:
            continue
        files += 1; courses += n
        d['courses'] = sorted(new, key=lambda x: (x['sector'], x['level'], x['name']))
        json.dump(d, open(f, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        sec = sorted({c['sector'] for c in new})
        if sec != P['sectors']:
            provs += 1; P['sectors'] = sec
    if provs:
        json.dump(idx, open(p, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'{courses} kursus di {files} provider dibetulkan; daftar sektor {provs} provider berubah')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data'))
