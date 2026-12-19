"""ボードごとのリンクプレビュー画像(src/surf_feel/static/og/<板>.<言語>.png、1200x630)を作り直す。

板を足したり名前を変えたりしたら実行する(Playwright と日本語・中国語のフォントが必要):
    python tools/og_boards.py && node tools/og_boards.js
"""
import json, re, sys
from html import escape
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "src"))
from surf_feel.dictionary import load_boards
from surf_feel.i18n import LANGS, board_text
from surf_feel.share import TEXT

base = (repo / "tools/og_base.html").read_text(encoding="utf-8")
svg = base[base.index("<svg"):base.index("</svg>") + 6]
FONT = {
    "ja": '"IPAPGothic", sans-serif',
    "en": '"Iowan Old Style", Palatino, "Libre Baskerville", "Noto Serif", "DejaVu Serif", Georgia, serif',
    "zh-TW": '"WenQuanYi Zen Hei", sans-serif',
}
out = repo / "tools/.og_build"
out.mkdir(exist_ok=True)
jobs = []
for b in load_boards().values():
    for lang in LANGS:
        name = board_text(b, lang)["name"]
        m = re.match(r"^(.*?)\s*[((](.*)[))]\s*$", name)
        main, sub = (m.group(1), m.group(2)) if m else (name, "")
        html = f"""<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><style>
body {{ margin:0; width:1200px; height:630px; position:relative; overflow:hidden;
       background: linear-gradient(180deg, #eeb891 0%, #f3c69f 297px); font-family: {FONT[lang]}; color:#24404a; }}
.hero {{ position:absolute; left:0; bottom:0; width:1200px; height:334px; }}
.wave {{ animation:none; }}
.brand {{ position:absolute; left:80px; top:44px; font-family:"DejaVu Serif", Georgia, serif; font-style:italic; font-weight:600; font-size:44px; }}
.eyebrow {{ position:absolute; left:82px; top:124px; font-size:34px; color:#a2512c; letter-spacing:.04em; font-weight:700; }}
.name {{ position:absolute; left:80px; top:172px; width:1040px; font-size:110px; font-weight:700; line-height:1.15; white-space:nowrap; }}
.sub {{ position:absolute; left:84px; top:300px; font-size:34px; color:#3d5a63; }}
</style></head><body>{svg}
<div class="brand">surf-feel</div>
<div class="eyebrow">{escape(TEXT[lang]["eyebrow_shared"])}</div>
<div class="name"><span id="n">{escape(main)}</span></div>
<div class="sub">{escape(sub)}</div>
<script>
const n = document.getElementById("n"); let size = 110;
while (n.getBoundingClientRect().width > 1040 && size > 40) {{ size -= 2; n.parentElement.style.fontSize = size + "px"; }}
</script></body></html>"""
        f = out / f"{b.id}.{lang}.html"
        f.write_text(html, encoding="utf-8")
        jobs.append([str(f.resolve()), str(repo / "src/surf_feel/static/og" / f"{b.id}.{lang}.png")])
(out / "jobs.json").write_text(json.dumps(jobs))
print(len(jobs))
