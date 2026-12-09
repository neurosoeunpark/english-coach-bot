"""
아티클 → 해외 저널(매거진) 스타일 PDF + 첫 페이지 미리보기 PNG

HTML/CSS로 지면을 짜고, 헤드리스 Chrome으로 PDF와 PNG를 만든다.
  - GitHub Actions(ubuntu-latest)에는 google-chrome이 기본 설치돼 있다.
  - 로컬에서는 Chrome 또는 Edge를 자동으로 찾는다. CHROME_PATH로 직접 지정할 수도 있다.
폰트는 assets/fonts 의 OFL 폰트(Playfair Display, Source Serif 4)를 쓴다.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "assets" / "fonts"
MASTHEAD = "The Morning Reader"

CHROME_CANDIDATES = [
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_chrome() -> str:
    custom = (os.getenv("CHROME_PATH") or "").strip()
    for c in ([custom] if custom else []) + CHROME_CANDIDATES:
        path = shutil.which(c) or (c if os.path.isfile(c) else None)
        if path:
            return path
    raise RuntimeError("Chrome을 찾지 못했습니다. CHROME_PATH 환경 변수로 경로를 지정해 주세요.")


def _esc(s: str) -> str:
    return html.escape(s, quote=False)


def _highlight(text_html: str, words: list[str]) -> str:
    for w in sorted(words, key=len, reverse=True):
        m = re.search(rf"(?<![\w>])({re.escape(_esc(w))})(?![\w<])", text_html, re.I)
        if m:
            text_html = text_html[:m.start()] + f'<b class="kw">{m.group(1)}</b>' + text_html[m.end():]
    return text_html


CSS = """
@font-face { font-family: 'Playfair'; src: url('{fonts}/PlayfairDisplay.ttf'); font-weight: 400 900; }
@font-face { font-family: 'Playfair'; src: url('{fonts}/PlayfairDisplay-Italic.ttf'); font-weight: 400 900; font-style: italic; }
@font-face { font-family: 'SourceSerif'; src: url('{fonts}/SourceSerif4.ttf'); font-weight: 200 900; }
@font-face { font-family: 'SourceSerif'; src: url('{fonts}/SourceSerif4-Italic.ttf'); font-weight: 200 900; font-style: italic; }

@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; background: #FBF8F1; color: #1B1B1B;
  -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: 'SourceSerif', Georgia, serif; font-size: 10.6pt; line-height: 1.54;
  font-variation-settings: 'opsz' 12; width: 210mm; }
.page { height: 297mm; overflow: hidden; padding: 13mm 17mm 10mm; display: flex; flex-direction: column; }
.page.flow { height: auto; min-height: 296mm; overflow: visible; }
.page + .page { break-before: page; }
.mini { display: flex; justify-content: space-between; align-items: baseline; padding-bottom: 2mm;
  border-bottom: 2.2pt solid #1B1B1B; }
.mini .name { font-family: 'Playfair'; font-weight: 800; font-size: 17pt; }
.mini .meta { font-size: 7.4pt; letter-spacing: .14em; text-transform: uppercase; color: #555; }
h1, .deck { text-wrap: balance; }

.topline { display: flex; justify-content: space-between; align-items: flex-end;
  font-size: 7.4pt; letter-spacing: .14em; text-transform: uppercase; color: #555; }
.masthead { font-family: 'Playfair'; font-weight: 800; font-size: 34pt; letter-spacing: -.01em;
  text-align: center; line-height: 1; margin: 2.5mm 0 2.2mm; }
.rule-double { border-top: 2.2pt solid #1B1B1B; border-bottom: .6pt solid #1B1B1B; height: 2.4pt; }

.kicker { margin-top: 7mm; color: #9E1B1F; font-size: 8pt; font-weight: 700;
  letter-spacing: .22em; text-transform: uppercase; }
h1 { font-family: 'Playfair'; font-weight: 700; font-size: 31pt; line-height: 1.06;
  letter-spacing: -.012em; margin: 2mm 0 3.2mm; }
.deck { font-style: italic; font-size: 13.2pt; line-height: 1.38; color: #3C3C3C;
  font-variation-settings: 'opsz' 20; margin: 0 0 4mm; max-width: 150mm; }
.byline { display: flex; justify-content: space-between; gap: 4mm; white-space: nowrap; border-top: .6pt solid #1B1B1B;
  border-bottom: .6pt solid #BDB6A6; padding: 1.6mm 0; margin-bottom: 5mm;
  font-size: 7.6pt; letter-spacing: .12em; text-transform: uppercase; color: #444; }
.byline b { color: #1B1B1B; }
.byline > span { flex: 0 0 auto; }
.byline > span:first-child { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.byline a { color: #9E1B1F; text-decoration: none; border-bottom: .5pt solid #9E1B1F; }
.byline .sep { color: #BDB6A6; margin: 0 .5em; }

.body { margin-bottom: 4mm; column-count: 2; column-gap: 8mm; column-rule: .4pt solid #D3CCBC;
  text-align: justify; hyphens: auto; -webkit-hyphens: auto; }
.body p { margin: 0 0 4.2mm; text-indent: 4.5mm; orphans: 2; widows: 2; }
.body p.first { text-indent: 0; }
.body p.first::first-letter { font-family: 'Playfair'; font-weight: 700; float: left;
  font-size: 46pt; line-height: .82; padding: 1.2mm 2mm 0 0; color: #9E1B1F; }
.body p.first .lead { font-variant: small-caps; letter-spacing: .04em; }
.kw { font-weight: 650; }
.pull { break-inside: avoid; margin: 3mm 0 4mm; padding: 3mm 0; border-top: 1.4pt solid #9E1B1F;
  border-bottom: .5pt solid #9E1B1F; font-family: 'Playfair'; font-style: italic; font-weight: 500;
  font-size: 14.5pt; line-height: 1.28; text-align: left; color: #2A2A2A; }
.end { color: #9E1B1F; font-size: 8pt; }

.notes-title { font-family: 'Playfair'; font-weight: 700; font-size: 24pt; margin: 5.5mm 0 .5mm; }
.notes-sub { font-style: italic; color: #555; margin: 0 0 4.5mm; font-size: 10.5pt; }
.notes { font-size: 10pt; }   /* JS가 페이지를 채우도록 조정 */
.notes h2 { font-family: 'Playfair'; font-weight: 700; font-size: 1.4em; margin: 0 0 .9em; letter-spacing: .01em; }
.notes h2 span { color: #9E1B1F; font-family: 'SourceSerif'; font-size: .55em; font-weight: 700;
  letter-spacing: .2em; text-transform: uppercase; margin-right: .7em; vertical-align: .25em; }
.glossary { display: grid; grid-auto-flow: column; grid-template-rows: repeat(var(--rows, 5), auto);
  grid-template-columns: 1fr 1fr; column-gap: 9mm; row-gap: 1em; }
.col-head { font-size: .72em; font-weight: 700; letter-spacing: .18em; text-transform: uppercase;
  color: #9E1B1F; padding-bottom: .5em; border-bottom: 1pt solid #9E1B1F; margin-bottom: .1em; }
.gloss { line-height: 1.5; break-inside: avoid; }
.gloss .w { display: block; font-family: 'Playfair'; font-style: italic; font-weight: 700; font-size: 1.28em;
  margin-bottom: .2em; }
.gloss .ex { display: block; color: #5A5A5A; font-style: italic; margin-top: .25em; }
.talk { margin-bottom: 5mm; margin-top: 2em; background: #F1EBDD; padding: 1.9em 1.9em 1em; }
.talk ol { list-style: none; margin: 0; padding: 0; counter-reset: q; }
.talk li { counter-increment: q; display: flex; align-items: baseline; gap: 1em;
  margin-bottom: 1.05em; line-height: 1.5; font-size: 1.12em; }
.talk li::before { content: counter(q); flex: 0 0 1.1em; font-family: 'Playfair'; font-weight: 700;
  font-size: 1.6em; line-height: 1; color: #9E1B1F; }
.colophon { margin-top: auto; padding-top: 1.6mm; border-top: .6pt solid #BDB6A6; display: flex;
  justify-content: space-between; font-size: 6.8pt; letter-spacing: .12em; text-transform: uppercase;
  color: #777; }
"""


# 각 페이지에서 data-fit 대상의 글자 크기를 키우거나 줄여, 내용이 A4 한 장을 꽉 채우게 맞춘다.
# 가장 작은 크기로도 넘치면 그 페이지는 자연스럽게 다음 장으로 흐르게 둔다.
FIT_JS = """
(async () => {
  await document.fonts.ready;
  // 출처·토픽·분량 줄은 항상 한 줄: 넘치면 글자 크기와 자간을 조금씩 줄인다 (최후엔 출처 이름 말줄임)
  for (const b of document.querySelectorAll('.byline')) {
    const left = b.firstElementChild;
    const over = () => b.scrollWidth > b.clientWidth + 1 || left.scrollWidth > left.clientWidth + 1;
    let fs = 7.6, ls = 0.12;
    while (over() && fs > 5.6) {
      fs -= 0.2; ls = Math.max(0.04, ls - 0.01);
      b.style.fontSize = fs + 'pt'; b.style.letterSpacing = ls + 'em';
    }
  }
  for (const page of document.querySelectorAll('.page[data-fit]')) {
    const el = page.querySelector(page.dataset.fit);
    const fits = () => page.scrollHeight <= page.clientHeight + 1;
    let lo = parseFloat(page.dataset.min), hi = parseFloat(page.dataset.max);
    el.style.fontSize = lo + 'pt';
    if (!fits()) { page.classList.add('flow'); continue; }
    for (let i = 0; i < 12; i++) {           // 이분 탐색
      const mid = (lo + hi) / 2;
      el.style.fontSize = mid + 'pt';
      if (fits()) lo = mid; else hi = mid;
    }
    el.style.fontSize = (lo - parseFloat(page.dataset.shrink || 0)) + 'pt';
    if (page.dataset.gap) {                  // 남은 공간은 문단 간격으로 나눠 준다 (mm)
      const ps = el.querySelectorAll(page.dataset.gap);
      let g0 = 4.2, g1 = 6.5;
      for (let i = 0; i < 10; i++) {
        const mid = (g0 + g1) / 2;
        ps.forEach(p => p.style.marginBottom = mid + 'mm');
        if (fits()) g0 = mid; else g1 = mid;
      }
      ps.forEach(p => p.style.marginBottom = g0 + 'mm');
    }
  }
  document.body.dataset.ready = '1';
})();
"""


def render_html(a: dict, *, issue_no: int, day: date, source_line: str, source_url: str = "") -> str:
    words = [v.get("in_text") or v["word"] for v in a["vocab"]]
    paras = [_highlight(_esc(p), words) for p in a["paragraphs"]]
    # 첫 문단 앞 몇 단어는 스몰캡(매거진 관례)
    first = paras[0]
    m = re.match(r"^(\S+(?:\s+\S+){0,3})", first)
    if m and "<" not in m.group(1):
        first = f'<span class="lead">{m.group(1)}</span>' + first[m.end():]
    blocks = [f'<p class="first">{first}</p>']
    for i, p in enumerate(paras[1:], 1):
        if i == 2 and a.get("pull_quote"):
            quote = _esc(a["pull_quote"].strip().strip('“”"'))
            blocks.append(f'<div class="pull">“{quote}”</div>')
        blocks.append(f"<p>{p}</p>")
    blocks[-1] = blocks[-1].replace("</p>", '&nbsp;<span class="end">■</span></p>')

    words_first = sorted(a["vocab"], key=lambda v: v.get("type") == "phrasal_verb")
    n_pv = sum(1 for v in a["vocab"] if v.get("type") == "phrasal_verb")
    heads = n_pv == len(a["vocab"]) // 2 and len(a["vocab"]) % 2 == 0
    half = len(words_first) // 2
    cols = [words_first[:half], words_first[half:]]
    gloss = "".join(
        (f'<div class="col-head">{"Words &amp; Expressions" if i == 0 else "Phrasal Verbs"}</div>' if heads else "")
        + "".join(
        f'<div class="gloss"><span class="w">{_esc(v["word"])}</span>{_esc(v["definition_en"])}'
        f'<span class="ex">{_esc(v["example"])}</span></div>' for v in col) for i, col in enumerate(cols))
    gloss_rows = half + (1 if heads else 0)
    qs = "".join(f"<li>{_esc(q)}</li>" for q in a["questions"])
    n_words = sum(len(p.split()) for p in a["paragraphs"])
    minutes = max(1, round(n_words / 130))

    src = _esc(source_line)
    if source_url:
        src = f'<a href="{html.escape(source_url)}">{src}&nbsp;↗</a>'
    byline_left = f"Source: {src}"
    if a.get("topic"):
        byline_left += f' <span class="sep">|</span> Topic: <b>{_esc(a["topic"])}</b>'
    colophon = (f'<div class="colophon"><span>{MASTHEAD} · No. {issue_no}</span>'
                f'<span>Written for one reader, every morning</span></div>')
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<style>{CSS.replace('{fonts}', FONTS.as_uri())}</style></head><body>
<section class="page" data-fit=".body" data-min="9.5" data-max="13" data-shrink="0.5" data-gap="p">
<div class="topline"><span>Vol. I · No. {issue_no}</span><span>Reading for Conversation</span>
<span>{day:%A, %B} {day.day}, {day.year}</span></div>
<div class="masthead">{MASTHEAD}</div>
<div class="rule-double"></div>
<div class="kicker">{_esc(a.get("kicker") or "Feature")}</div>
<h1>{_esc(a["title"])}</h1>
<p class="deck">{_esc(a.get("deck") or "")}</p>
<div class="byline"><span>{byline_left}</span><span><b>{minutes} min read</b> · {n_words} words · Level B1–B2</span></div>
<div class="body">{''.join(blocks)}</div>
{colophon}
</section>
<section class="page" data-fit=".notes" data-min="7" data-max="12.5">
<div class="mini"><span class="name">{MASTHEAD}</span><span class="meta">Study Notes · No. {issue_no} · {day:%b} {day.day}, {day.year}</span></div>
<div class="notes-title">Before You Talk</div>
<p class="notes-sub">Notes on “{_esc(a["title"])}”</p>
<div class="notes">
  <h2><span>Glossary</span>Words to Know</h2>
  <div class="glossary" style="--rows: {gloss_rows}">{gloss}</div>
  <div class="talk"><h2><span>Discuss</span>Talking Points</h2><ol>{qs}</ol></div>
</div>
{colophon}
</section>
<script>{FIT_JS}</script>
</body></html>"""


def _run_chrome(args: list[str]) -> None:
    with tempfile.TemporaryDirectory() as profile:
        cmd = [find_chrome(), "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
               "--allow-file-access-from-files", "--virtual-time-budget=8000",
               f"--user-data-dir={profile}", *args]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"Chrome 실행 실패 ({r.returncode}): {r.stderr[-500:]}")


def render_files(a: dict, out_dir: Path, *, issue_no: int, day: date, source_line: str, source_url: str = "",
                 stem: str = "article") -> tuple[Path, Path]:
    """→ (pdf 경로, 첫 페이지 png 경로)"""
    out_dir = out_dir.resolve()      # Chrome에는 절대 경로를 넘겨야 한다
    out_dir.mkdir(parents=True, exist_ok=True)
    page = out_dir / f"{stem}.html"
    page.write_text(render_html(a, issue_no=issue_no, day=day, source_line=source_line,
                                       source_url=source_url), encoding="utf-8")
    pdf, png = out_dir / f"{stem}.pdf", out_dir / f"{stem}.png"
    for f in (pdf, png):              # 예전 결과물이 남아 있으면 실패를 못 알아채므로 먼저 지운다
        f.unlink(missing_ok=True)
    url = page.resolve().as_uri()
    _run_chrome(["--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={pdf}", url])
    # A4 = 794×1123 CSS px. 1.5배로 찍어 디스코드 미리보기를 선명하게
    _run_chrome(["--window-size=794,1123", "--force-device-scale-factor=1.5", f"--screenshot={png}", url])
    if not pdf.exists() or not png.exists():
        raise RuntimeError("PDF/PNG 파일이 만들어지지 않았습니다.")
    return pdf, png
