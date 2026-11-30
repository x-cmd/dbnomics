"""Re-frame every chart on the site in the draw editorial style.

Decode each draw option found in the markdown, wrap it in the house frame
(warm paper background, ink typography, hairline axes, source footnote) and
re-run the label fitter at the chart's own canvas size - new fonts change the
geometry, so a chart that was clean can collide after styling.

usage:
    python3 tools/restyle.py                      # every page + README.md
    python3 tools/restyle.py docs/2-indicators/01-gdp  # one page directory
    python3 tools/restyle.py docs/2-indicators/01-gdp/en.md [--dry]
"""
import glob
import json
import os
import sys
import urllib.parse
import copy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mkchart import fit_labels, label_collisions, render, style_option  # noqa: E402
from refit import URL_RE, canvas_of, encode, option_of  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# the footnote is part of the chart, so it follows the page language
SOURCE = {
    'en': 'Source: DBnomics',
    'cn': '数据来源：DBnomics',
    'ja': 'データソース：DBnomics',
    'de': 'Quelle: DBnomics',
    'pt-br': 'Fonte: DBnomics',
}


def lang_of(path):
    base = os.path.splitext(os.path.basename(path))[0]
    return base if base in SOURCE else 'en'


def restyled(url, lang):
    """(styled option, canvas) for one chart URL."""
    opt = option_of(url)
    w, h = canvas_of(url)
    opt = style_option(opt, SOURCE[lang], w)
    return opt, w, h


def _pre_repair(opt, h0):
    """Deterministic fixes for known-bad layouts, applied before the label
    fitter runs. Server renders are flaky under load, so these patterns are
    normalized by construction instead of being left to a borderline
    measurement: a flaky "clean" must still ship a good chart.
    """
    o = copy.deepcopy(opt)

    # dual value axes: the second axis' name and top tick land on the draw
    # watermark pill in the top-right corner - drop the plot below it
    ya = o.get('yAxis')
    yaxes = [y for y in (ya if isinstance(ya, list) else [ya]) if isinstance(y, dict)]
    if len(yaxes) >= 2 and any(y.get('name') for y in yaxes):
        top = (o.get('grid') or {}).get('top')
        if not top or top < 88:
            o.setdefault('grid', {})['top'] = 88

    # dense rows on a category y axis: grow the canvas with margin (the
    # fitter's own candidates only appear when its render agrees there is
    # trouble, which is exactly when it is least trustworthy)
    if ya is not None and not o.get('_canvas'):
        for y in yaxes:
            ycat = y.get('type') == 'category' or (y.get('type') is None and y.get('data'))
            if not ycat:
                continue
            n = len(y.get('data') or [])
            fs = (y.get('axisLabel') or {}).get('fontSize', 9)
            if n >= 2 and (h0 - 150) / n < fs * 1.5:
                h2 = min(1200, int(fs * 2.0 * n + 160))
                if h2 > h0:
                    o['_canvas'] = {'w': None, 'h': h2}
    # maps: keep the platform's own overlap guard on province/state labels
    for s in o.get('series') or []:
        if isinstance(s, dict) and s.get('type') == 'map' and 'labelLayout' not in s:
            s['labelLayout'] = {'hideOverlap': True}
    return o


def is_styled(opt):
    """True when a previous pass already framed this option."""
    if opt.get('backgroundColor') != '#FAF8F5':
        return False
    ts = opt.get('textStyle') or {}
    if 'PingFang SC' not in (ts.get('fontFamily') or ''):
        return False
    kinds = {s.get('type') for s in opt.get('series') or [] if isinstance(s, dict)}
    if opt.get('xAxis') is None or kinds & {'heatmap', 'map'}:
        return True
    return any((g.get('style') or {}).get('text') for g in opt.get('graphic') or []
               if isinstance(g, dict))


def process(path, dry=False, force=False):
    text = open(path).read()
    lang = lang_of(path)
    seen = {}

    def repl(m):
        old = m.group(0)
        explore = bool(m.group(1))
        if old in seen:
            return seen[old]
        try:
            opt = option_of(old)
            if not force and is_styled(opt):
                seen[old] = old
                return old
            opt, w, h = restyled(old, lang)
            opt = _pre_repair(opt, h)
        except Exception as e:
            print(f'  ! cannot decode {old[:60]}...: {e}', flush=True)
            seen[old] = old
            return old
        title = (opt.get('title') or {}).get('text', '')

        def enc(o):
            c = o.get('_canvas') or {}
            return encode(o, c.get('w') or w, c.get('h') or h)

        cand, u, bad = fit_labels(opt, {'w': w, 'h': h, 'title': title}, enc)
        cw, ch = canvas_of(u)
        if bad and all('Edit @X-CMD' in pair[:2] for pair in bad):
            # the draw watermark pill sits in the top-right corner; drop the
            # plot below it instead of leaving labels under the pill
            for top in (76, 88, 100):
                o2 = copy.deepcopy(cand)
                o2.setdefault('grid', {})['top'] = top
                u2 = encode(o2, cw, ch)
                try:
                    if not label_collisions(render(u2)):
                        cand, u, bad = o2, u2, []
                        break
                except Exception:
                    continue
        new_opt = json.loads(urllib.parse.parse_qs(
            urllib.parse.urlparse(u).query)['d'][0])
        new = encode(new_opt, cw, ch, explore)
        if bad:
            print(f'  ! {title}: {len(bad)} label collisions left', flush=True)
        else:
            try:
                n = len(label_collisions(render(new)))
                print(f'  ok {title}: {"clean" if not n else str(n) + " left"}', flush=True)
            except Exception as e:
                print(f'  ! {title}: cannot render ({e})', flush=True)
        seen[old] = new
        return new

    out = URL_RE.sub(repl, text)
    if not dry and out != text:
        open(path, 'w').write(out)
        print(f'  wrote {path} ({len(seen)} charts)')
    return seen


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a not in ('--dry', '--force')]
    dry = '--dry' in sys.argv[1:]
    force = '--force' in sys.argv[1:]
    targets = args or sorted(glob.glob(os.path.join(ROOT, 'docs', '*', '*')))
    files = []
    for t in targets:
        t = os.path.join(ROOT, t) if not os.path.isabs(t) else t
        if os.path.isdir(t):
            files += sorted(glob.glob(os.path.join(t, '*.md')))
        elif t.endswith('.md'):
            files.append(t)
    if not args:
        files.append(os.path.join(ROOT, 'README.md'))
    # rendering is network-bound; overlap the pages (gently - a slammed
    # server drops candidates on render timeouts and returns jittery
    # font metrics, and both make the fitter's verdicts unreliable)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(process, f, dry, force): f for f in files}
        for fut in as_completed(futs):
            f = futs[fut]
            try:
                fut.result()
                print(f'done {f.replace(ROOT + "/", "")}', flush=True)
            except Exception as e:
                print(f'! {f}: {e}', flush=True)
