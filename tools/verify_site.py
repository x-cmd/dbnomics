"""Final gate: render every chart URL on the site, assert zero label
collisions, and check the editorial frame (background, footnote where due).

usage: python3 tools/verify_site.py
"""
import glob
import json
import os
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mkchart import label_collisions, render  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL_RE = re.compile(
    r'https://x-cmd[.]com/draw/(explore/)?echarts[?]d=[^&\s")]+(?:&w=\d+)?(?:&h=\d+)?')

SOURCES = {'Source: DBnomics', '数据来源：DBnomics', 'Quelle: DBnomics',
           'Fonte: DBnomics', 'Fuente: DBnomics', 'データソース：DBnomics'}


def charts():
    """(file, url, option) for every unique chart URL, in site order."""
    out = []
    seen = set()
    files = sorted(glob.glob(os.path.join(ROOT, 'docs', '*', '*', '*.md')))
    files.append(os.path.join(ROOT, 'README.md'))
    for f in files:
        for m in URL_RE.finditer(open(f).read()):
            url = m.group(0)
            try:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                key = (q['d'][0], q.get('w', [''])[0], q.get('h', [''])[0])
                opt = json.loads(q['d'][0])
            except Exception:
                continue
            if key in seen:
                continue
            seen.add(key)
            out.append((f, url, opt))
    return out


def check(item):
    f, url, opt = item
    rel = f.replace(ROOT + '/', '')
    problems = []
    try:
        svg = render(url)
        bad = label_collisions(svg)
        for pair in bad:
            problems.append(f'collision {pair}')
    except Exception as e:
        problems.append(f'render failed: {e}')
    if opt.get('backgroundColor') != '#FAF8F5':
        problems.append('missing paper background')
    kinds = {s.get('type') for s in opt.get('series') or [] if isinstance(s, dict)}
    has_axes = opt.get('xAxis') is not None
    notes = {(g.get('style') or {}).get('text')
             for g in opt.get('graphic') or [] if isinstance(g, dict)}
    n_notes = len(notes & SOURCES)
    if has_axes and not kinds & {'heatmap', 'map'} and n_notes != 1:
        problems.append(f'footnote count {n_notes}')
    if notes & SOURCES and (not has_axes or kinds & {'heatmap', 'map'}):
        problems.append('footnote where it does not belong')
    if len(notes & SOURCES) > 1:
        problems.append('duplicate footnotes')
    return rel, (opt.get('title') or {}).get('text', ''), problems


if __name__ == '__main__':
    items = charts()
    print(f'{len(items)} unique charts')
    n_bad = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for rel, title, problems in pool.map(check, items):
            if problems:
                n_bad += 1
                print(f'! {rel} | {title[:50]}')
                for p in problems:
                    print(f'    {p}')
    print('ALL CLEAN' if not n_bad else f'{n_bad} charts with problems')
    sys.exit(1 if n_bad else 0)
