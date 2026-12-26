#!/usr/bin/env python3
"""Layer 4: open a page in a real browser, the way a visitor would.

Loads it at 375 px and at 1440 px, takes pictures, and measures contrast, type, sideways scrolling, layout shift, errors and
every section on the page. Then it cuts the network and checks that the page survives.

    python layer4_sandboxes/web_page_check.py index.html --out check/
    python layer4_sandboxes/web_page_check.py ./dist
    python layer4_sandboxes/web_page_check.py http://localhost:3000

Needs `pip install playwright`. It uses Chrome or Edge if you have one. Otherwise run `playwright install chromium`, or set
STUDIO_CHROME to a browser's full path.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import os
import re
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent / "veteran_vaults" / "full_stack_product_pro.json"
SIZES = {"phone": (375, 812), "desktop": (1440, 900)}
MAX_HEIGHT = 5000
SOURCE_EXT = {".html", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".mjs"}
SKIP = {"node_modules", ".git", ".next", ".venv", "venv", "vendor", "__pycache__"}


class SandboxUnavailable(RuntimeError):
    """The tool this check depends on is missing, so nothing was verified."""


WATCH_SHIFT = """
window.__shift = 0;
try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__shift += e.value; })
  .observe({type: 'layout-shift', buffered: true}); } catch {}
"""

MEASURE = r"""
(planned) => {
  const shown = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05 && r.width > 0 && r.height > 0; };
  const rgba = c => { const m = c.match(/[\d.]+/g); return m ? [+m[0], +m[1], +m[2], m[3] === undefined ? 1 : +m[3]] : null; };
  const lum = ([r, g, b]) => { const f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const background = e => { const layers = [];
    for (let n = e; n; n = n.parentElement) { const s = getComputedStyle(n);
      if (s.backgroundImage !== 'none') return null;
      const c = rgba(s.backgroundColor); if (c && c[3] > 0) { layers.push(c); if (c[3] === 1) break; } }
    return layers.reverse().reduce((under, c) => over(c, under), [255, 255, 255, 1]); };
  const label = e => (e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 50);
  const name = e => e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.classList.length ? '.' + [...e.classList].slice(0, 2).join('.') : '');

  const texts = [...document.body.querySelectorAll('*')].filter(e => shown(e) && !['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG'].includes(e.tagName.toUpperCase())
    && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1));
  const low = [], fonts = {}, sizes = {}, small = [], tight = [], wide = []; let unknown = 0;
  for (const e of texts) { const s = getComputedStyle(e), size = parseFloat(s.fontSize), said = label(e);
    const family = s.fontFamily.split(',')[0].replace(/["']/g, '').trim();
    if (!/mono|courier|consol/i.test(family)) fonts[family] = (fonts[family] || 0) + said.length;
    sizes[Math.round(size * 2) / 2] = 1;
    const bg = background(e), fg = rgba(s.color);
    if (!bg) unknown++; else if (fg) { const a = lum(over(fg, bg)), b = lum(bg), ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      if (ratio < planned.contrast) low.push({ text: said, ratio: +ratio.toFixed(2), element: name(e) }); }
    if (['P', 'LI', 'DD', 'BLOCKQUOTE'].includes(e.tagName) && said.length > 30) { if (size < planned.body) small.push({ text: said, px: size });
      const lines = parseFloat(s.lineHeight) / size; if (e.getBoundingClientRect().height > size * 2.6) { if (lines && lines < planned.leading) tight.push({ text: said, ratio: +lines.toFixed(2) });
        const chars = e.getBoundingClientRect().width / (size * .48); if (chars > planned.chars && e.innerText.length > planned.chars) wide.push({ text: said, chars: Math.round(chars) }); } } }

  // The blocks a visitor sees as sections: the header, the footer, and the children of main.
  let root = document.querySelector('main') || document.body;
  while (root.children.length === 1 && ![...root.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) root = root.children[0];
  const outside = root === document.body ? [] : [...document.querySelectorAll('header, nav, footer, aside')].filter(e => !root.contains(e) && !e.parentElement.closest('header, nav, footer, aside'));
  const expand = e => e.tagName === 'MAIN' ? [...e.children] : [e];
  const blocks = [...outside, ...[...root.children].flatMap(expand)].filter(e => shown(e) && e.getBoundingClientRect().height >= 40 && !['SCRIPT', 'STYLE'].includes(e.tagName));
  const matches = {}; const bad = [];
  for (const q of planned.selectors) { try { matches[q] = [...document.querySelectorAll(q)]; } catch { bad.push(q); matches[q] = []; } }
  const covers = (el, block) => el === block || (block.children.length === 1 && block.children[0] === el);
  const sections = blocks.map(b => ({ name: name(b), text: label(b), planned: planned.selectors.filter(q => matches[q].some(el => covers(el, b))) }));
  const html = Object.fromEntries(Object.entries(matches).filter(([, els]) => els.length).map(([q, els]) => [q, els.map(e => e.outerHTML).join('\n')]));

  const hue = ([r, g, b]) => { r /= 255; g /= 255; b /= 255; const x = Math.max(r, g, b), n = Math.min(r, g, b), d = x - n; if (d < .15) return null;
    return ((x === r ? (g - b) / d : x === g ? 2 + (b - r) / d : 4 + (r - g) / d) * 60 + 360) % 360; };
  const purple = [...document.querySelectorAll('*')].filter(shown).filter(e => { const s = getComputedStyle(e).backgroundImage; if (!/gradient/.test(s)) return false;
    const h = (s.match(/rgba?\([^)]+\)/g) || []).map(c => hue(rgba(c))).filter(v => v !== null); return h.some(v => v > 250 && v < 300) && h.some(v => (v >= 190 && v <= 250) || (v >= 300 && v < 340)); }).map(name);

  const buttons = [...document.querySelectorAll('button, a, input[type=submit], [role=button]')].filter(shown);
  const isButton = e => e.tagName !== 'A' || e.getAttribute('role') === 'button' || (rgba(getComputedStyle(e).backgroundColor) || [0, 0, 0, 0])[3] > 0 || parseFloat(getComputedStyle(e).borderTopWidth) > 0;
  const fold = buttons.filter(e => isButton(e) && e.getBoundingClientRect().bottom <= innerHeight && !e.closest('nav')).map(label).filter(Boolean);
  const tiny = buttons.filter(e => isButton(e) && Math.min(e.getBoundingClientRect().width, e.getBoundingClientRect().height) < planned.tap).map(label);
  const all = document.body.innerText;
  return { low, unknown, fonts, sizes: Object.keys(sizes).map(Number).sort((a, b) => a - b), small, tight, wide, sections, html, bad, purple, fold, tiny,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    sticking: [...document.querySelectorAll('body *')].filter(e => shown(e) && e.getBoundingClientRect().right > innerWidth + 1).slice(0, 3).map(name),
    h1: document.querySelectorAll('h1').length, noAlt: [...document.images].filter(i => shown(i) && !i.hasAttribute('alt')).length,
    noLabel: [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')].filter(f => shown(f) && !f.labels?.length && !f.getAttribute('aria-label') && !f.getAttribute('aria-labelledby')).length,
    lorem: /lorem ipsum/i.test(all), emoji: (all.match(/\p{Extended_Pictographic}/gu) || []).length, shift: +(window.__shift || 0).toFixed(3),
    height: document.documentElement.scrollHeight, title: document.title, text: all.slice(0, 20000) };
}
"""


@contextmanager
def served(target: str):
    """Give back an address the browser can open. Files are served on this computer only, while the check runs."""
    if re.match(r"https?://", target):
        yield target
        return
    path = Path(target).expanduser().resolve()
    folder, page = (path, "index.html") if path.is_dir() else (path.parent, path.name)
    if not (folder / page).is_file():
        raise ValueError(f"There is no {page} in {folder}. For a project that has to be built, start it and pass its address, such as http://localhost:3000.")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/{page}"
    finally:
        server.shutdown()
        server.server_close()


def launch(playwright):
    choices = [{"executable_path": os.environ["STUDIO_CHROME"]}] if os.environ.get("STUDIO_CHROME") else [{"channel": "chrome"}, {"channel": "msedge"}, {}]
    problems = []
    for choice in choices:
        try:
            return playwright.chromium.launch(**choice)
        except Exception as err:
            problems.append(str(err).splitlines()[0][:120])
    raise SandboxUnavailable(f"No browser was found. Install Chrome, or run: \"{sys.executable}\" -m playwright install chromium. ({problems[-1]})")


def read_source(target: str) -> list[str]:
    """Look for swallowed errors in the project's own files. Built and third-party files are skipped."""
    if re.match(r"https?://", target):
        return []
    path = Path(target).expanduser().resolve()
    files = [path] if path.is_file() else [f for f in path.rglob("*") if f.suffix in SOURCE_EXT and not SKIP & set(f.parts) and ".min." not in f.name][:400]
    found = []
    for file in files:
        try:
            code = file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if len(code) > 400_000:
            continue
        for pattern, problem in ((r"catch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*\s*|/\*.*?\*/\s*)*\}", "an empty catch block"),
                                 (r"\.catch\(\s*(?:\(\s*\w*\s*\)|\w+)\s*=>\s*(?:\{\s*\}|null|undefined)\s*\)", "a catch that throws the error away"),
                                 (r"catch\s*\((\w+)\)\s*\{\s*console\.\w+\([^)]*\);?\s*\}", "a catch that only logs, so the visitor never finds out")):
            for match in re.finditer(pattern, code, re.S):
                found.append(f"{file.name} line {code[:match.start()].count(chr(10)) + 1} has {problem}. Tell the visitor what happened and what to do.")
    return found[:6]


def analyse(target: str | Path, selectors: list[str] | None = None, out_dir: str | Path | None = None) -> dict:
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise SandboxUnavailable(f"The web check needs Playwright. Run: \"{sys.executable}\" -m pip install playwright") from None
    target = str(target)
    lim = json.loads(VAULT.read_text(encoding="utf-8"))["limits"]
    out = Path(out_dir or tempfile.mkdtemp(prefix="studio_web_"))
    out.mkdir(parents=True, exist_ok=True)
    settings = {"selectors": selectors or [], "contrast": lim["contrast_min"], "body": lim["body_font_min_px"], "leading": lim["line_height_min"],
                "chars": lim["line_chars_max"], "tap": lim["tap_target_min_px"]}
    hard, warn, images, guide, seen = [], [], [], [], {}

    with served(target) as address, sync_playwright() as playwright:
        browser = launch(playwright)
        try:
            for size, (width, height) in SIZES.items():
                page = browser.new_page(viewport={"width": width, "height": height})
                page.add_init_script(WATCH_SHIFT)
                errors, calls = [], []
                page.on("pageerror", lambda e, errors=errors: errors.append(f"crash: {str(e).splitlines()[0][:160]}"))
                page.on("console", lambda m, errors=errors: errors.append(f"console: {m.text[:160]}") if m.type == "error" and "favicon" not in f"{m.text} {m.location}" else None)
                page.on("request", lambda r, calls=calls: calls.append(r.url) if r.resource_type in {"fetch", "xhr"} else None)
                try:
                    reply = page.goto(address, wait_until="load", timeout=30000)
                except Error as err:
                    raise ValueError(f"The page did not open: {str(err).splitlines()[0][:200]}") from None
                if reply and reply.status >= 400:
                    raise ValueError(f"The page answered with status {reply.status}.")
                page.wait_for_timeout(1200)
                data = seen[size] = page.evaluate(MEASURE, settings)
                for name, options in (("first_screen", {}), ("whole_page", {"full_page": True, "clip": {"x": 0, "y": 0, "width": width, "height": min(data["height"], MAX_HEIGHT)}})):
                    file = out / f"{size}_{name}.png"
                    page.screenshot(path=str(file), **options)
                    images.append(str(file))
                    guide.append(f"{size}, {name.replace('_', ' ')}")
                hard += [f"On {size}, the page reports an error. {e}" for e in dict.fromkeys(errors)][:3]
                page.close()

                if calls and size == "phone":
                    # Cut the network for data requests only, and see whether the page falls over.
                    page = browser.new_page(viewport={"width": width, "height": height})
                    crashes = []
                    page.on("pageerror", lambda e: crashes.append(str(e).splitlines()[0][:160]))
                    page.route("**/*", lambda route: route.abort() if route.request.resource_type in {"fetch", "xhr"} else route.continue_())
                    page.goto(address, wait_until="load", timeout=30000)
                    page.wait_for_timeout(1200)
                    if crashes:
                        hard.append(f"When a data request fails, the page crashes instead of telling the visitor: {crashes[0]}")
                    page.screenshot(path=str(out / "phone_no_network.png"))
                    images.append(str(out / "phone_no_network.png"))
                    guide.append("phone, first screen with every data request failing")
                    page.close()
        finally:
            browser.close()

    phone, desktop = seen["phone"], seen["desktop"]
    if phone["overflow"] > 1:
        hard.append(f"On a 375 px phone the page scrolls sideways by {phone['overflow']} px. Sticking out: {', '.join(phone['sticking']) or 'unknown'}.")
    low = {i["text"]: i for d in (phone, desktop) for i in d["low"]}
    for item in list(low.values())[:5]:
        hard.append(f"Contrast is {item['ratio']}:1 on \"{item['text']}\" ({item['element']}). It needs {lim['contrast_min']}:1.")
    if len(low) > 5:
        hard.append(f"And {len(low) - 5} more texts with low contrast.")
    fonts = sorted(desktop["fonts"], key=desktop["fonts"].get, reverse=True)
    if len(fonts) > lim["font_families_hard_max"]:
        hard.append(f"{len(fonts)} font families are used: {', '.join(fonts)}. Use {lim['font_families_max']}.")
    elif len(fonts) > lim["font_families_max"]:
        warn.append(f"{len(fonts)} font families are used: {', '.join(fonts)}.")
    if phone["small"]:
        hard.append(f"Body text is {phone['small'][0]['px']:g} px on a phone (\"{phone['small'][0]['text']}\"). The minimum is {lim['body_font_min_px']} px.")
    if desktop["purple"]:
        hard.append(f"Purple-to-blue gradient on {', '.join(desktop['purple'][:3])}. It is on the ban list.")
    if desktop["lorem"] or phone["lorem"]:
        hard.append("There is lorem ipsum on the page.")
    if desktop["bad"]:
        hard.append(f"These planned selectors are not valid CSS: {', '.join(desktop['bad'])}.")
    shift = max(phone["shift"], desktop["shift"])
    if shift > lim["layout_shift_max"]:
        hard.append(f"The layout jumps while loading (shift {shift}).")
    elif shift > lim["layout_shift_warn"]:
        warn.append(f"The layout moves while loading (shift {shift}).")
    hard += read_source(target)

    if len(desktop["sizes"]) > lim["font_sizes_max"]:
        warn.append(f"{len(desktop['sizes'])} different text sizes are used ({', '.join(f'{s:g}' for s in desktop['sizes'])}). That isn't a scale.")
    if desktop["tight"]:
        warn.append(f"Line height is only {desktop['tight'][0]['ratio']} on \"{desktop['tight'][0]['text']}\".")
    if desktop["wide"]:
        warn.append(f"Lines run to about {desktop['wide'][0]['chars']} characters on \"{desktop['wide'][0]['text']}\".")
    if desktop["unknown"]:
        warn.append(f"{desktop['unknown']} text(s) sit on an image or gradient, so contrast has to be judged by eye.")
    if not desktop["fold"]:
        warn.append("No button is visible on the first desktop screen.")
    if desktop["h1"] != 1:
        warn.append(f"The page has {desktop['h1']} h1 headings. It should have one.")
    if desktop["noAlt"]:
        warn.append(f"{desktop['noAlt']} image(s) have no alt attribute.")
    if desktop["noLabel"]:
        warn.append(f"{desktop['noLabel']} form field(s) have no label.")
    if phone["tiny"]:
        warn.append(f"These buttons are too small for a thumb: {', '.join(phone['tiny'][:4])}.")
    if desktop["emoji"] >= 3:
        warn.append(f"{desktop['emoji']} emoji are used as decoration.")

    return {"kind": "web", "title": desktop["title"], "sections": desktop["sections"], "fonts": fonts, "text_sizes_px": desktop["sizes"],
            "first_screen_buttons": desktop["fold"], "layout_shift": shift, "page_height_px": {"phone": phone["height"], "desktop": desktop["height"]},
            "visible_text": desktop["text"], "parts": {f"section:{q}": hashlib.sha256(re.sub(r"\s+", " ", h).encode()).hexdigest()[:16] for q, h in desktop["html"].items()},
            "hard_fails": hard, "warnings": warn, "images": images, "image_guide": "In order: " + "; ".join(guide)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="an .html file, a folder with index.html, or an address")
    ap.add_argument("--out", help="folder for the pictures")
    args = ap.parse_args()
    try:
        report = analyse(args.target, out_dir=args.out)
    except (SandboxUnavailable, ValueError) as err:
        print(f"NOT CHECKED: {err}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in report.items() if k not in {"parts", "visible_text"}}, indent=2, ensure_ascii=False))
    return 1 if report["hard_fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
