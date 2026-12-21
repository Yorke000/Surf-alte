"""シェア用のボードページ(/b/<ボードID>)。

提案の結果を SNS で共有すると、このページのリンクが貼られる。
  - リンクのプレビューに、板の名前が入った画像が出る(static/og/<id>.<lang>.png)
  - ページには板の説明と「自分のフィールでも試す」ボタンがある
  - ?f=70.50.30.20.60.40 のように6軸の値が付いていれば、その人のフィールを棒で見せる

入力した文章はリンクに含めない(板の種類と6軸の数字だけ)。
検索エンジン向けのボード紹介ページも兼ねる。
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from urllib.parse import quote

from .axes import AXIS_KEYS
from .dictionary import Board
from .i18n import LANGS, axis_label, board_text
from .models import FeelVector
from .temperament import read_temperament

STATIC_DIR = Path(__file__).resolve().parent / "static"

TEXT: dict[str, dict[str, str]] = {
    "ja": {
        "site": "surf-feel — フィールからボードを選ぶ",
        "eyebrow_temper": "この人のサーフ気質",
        "og_temper": "私のサーフ気質は「{temper}」。合う板は「{name}」でした",
        "cta_temper": "自分のサーフ気質も見てみる",
        "eyebrow_shared": "フィールから見つけた一本",
        "eyebrow_guide": "ボードガイド",
        "feel_shared": "この一本にたどり着いたフィール",
        "feel_board": "この板のフィール",
        "fin": "フィン",
        "cta": "自分のフィールでも試す",
        "cta_lead": "気持ちよかった一本を言葉にすると、あなたに合うボードが出てきます。無料・登録なし。",
        "others": "ほかのボード",
        "og_shared": "私のフィールに合う一本は「{name}」でした",
        "og_guide": "{name}は、どんな乗り味の板？",
        "sep": "。",
    },
    "en": {
        "site": "surf-feel — find your board by feel",
        "eyebrow_temper": "Their surf temperament",
        "og_temper": "My surf temperament: {temper}. My board: {name}",
        "cta_temper": "Find your own surf temperament",
        "eyebrow_shared": "A board found by feel",
        "eyebrow_guide": "Board guide",
        "feel_shared": "The feel that led here",
        "feel_board": "How this board feels",
        "fin": "Fins",
        "cta": "Try it with your own feel",
        "cta_lead": "Describe the best wave you've ridden and get the board that fits that feeling. Free, no sign-up.",
        "others": "Other boards",
        "og_shared": "My feel says: {name}",
        "og_guide": "{name}: how does it ride?",
        "sep": ". ",
    },
    "zh-TW": {
        "site": "surf-feel — 用感覺找衝浪板",
        "eyebrow_temper": "這個人的衝浪氣質",
        "og_temper": "我的衝浪氣質是「{temper}」，適合的板是「{name}」",
        "cta_temper": "看看你的衝浪氣質",
        "eyebrow_shared": "用感覺找到的那塊板",
        "eyebrow_guide": "板型指南",
        "feel_shared": "找到這塊板的感覺",
        "feel_board": "這塊板的感覺",
        "fin": "舵",
        "cta": "用你的感覺試試",
        "cta_lead": "把最舒服的那道浪寫下來，就能找到適合你的板。免費、不用註冊。",
        "others": "其他板型",
        "og_shared": "我的感覺對應的板是「{name}」",
        "og_guide": "{name}，騎起來是什麼感覺？",
        "sep": "。",
    },
}


def parse_feel(value: object) -> list[float] | None:
    """'70.50.30.20.60.40' → [0.7, 0.5, ...]。形が違えば None。"""
    parts = str(value or "").split(".")
    if len(parts) != len(AXIS_KEYS) or not all(p.isdigit() and len(p) <= 3 for p in parts):
        return None
    nums = [int(p) for p in parts]
    if any(n > 100 for n in nums):
        return None
    return [n / 100 for n in nums]


def encode_feel(feel: dict) -> str:
    return ".".join(str(round(float(feel.get(k, 0)) * 100)) for k in AXIS_KEYS)


def board_url(origin: str, board_id: str, lang: str, feel: str = "", ref: str = "") -> str:
    url = f"{origin}/b/{board_id}?lang={quote(lang)}"
    if feel:
        url += f"&f={feel}"
    if ref:
        url += f"&ref={quote(ref)}"
    return url


def render_board_page(
    board: Board, boards: dict[str, Board], lang: str, origin: str = "",
    feel: list[float] | None = None,
) -> str:
    """ボードページの HTML を返す。値はすべてエスケープして埋める。"""
    t = TEXT[lang]
    bt = board_text(board, lang)
    shared = feel is not None
    values = feel if shared else board.feel.as_list()
    og_title = (t["og_shared"] if shared else t["og_guide"]).format(name=bt["name"])
    # シェアされた結果なら、板より先に「サーフ気質」を見せる(人は板より自分の話をシェアしたい)
    temper = read_temperament(FeelVector(**dict(zip(AXIS_KEYS, values))), lang) if shared else None
    if temper:
        og_title = t["og_temper"].format(temper=temper["name"], name=bt["name"])
    description = f"{bt['character']}{t['sep']}{t['cta_lead']}"

    bars = "".join(
        f'<div class="axis-row"><span class="axis-label">{escape(axis_label(k, lang))}</span>'
        f'<span class="axis-track"><span class="axis-fill" style="width:{round(v * 100)}%"></span></span>'
        f'<span class="axis-value">{v:.2f}</span></div>'
        for k, v in zip(AXIS_KEYS, values)
    )
    others = "".join(
        f'<a href="/b/{escape(b.id)}?lang={escape(lang)}">{escape(board_text(b, lang)["name"])}</a>'
        for b in boards.values() if b.id != board.id
    )
    alternates = "".join(
        f'<link rel="alternate" hreflang="{code}" href="{escape(board_url(origin, board.id, code))}">'
        for code in LANGS
    )
    ref = "share" if shared else "board"
    fills = {
        "HTML_LANG": lang,
        "PAGE_TITLE": f"{og_title} | surf-feel",
        "OG_TITLE": og_title,
        "DESCRIPTION": description,
        "CANONICAL": board_url(origin, board.id, lang),
        "OG_IMAGE": f"{origin}/og/{board.id}.{lang}.png",
        "EYEBROW": t["eyebrow_shared" if shared else "eyebrow_guide"],
        "NAME": bt["name"],
        "CHARACTER": bt["character"],
        "FEEL_TITLE": t["feel_shared" if shared else "feel_board"],
        "FIN_LABEL": t["fin"],
        "FIN_SETUP": bt["fin_setup"],
        "FIN_REASON": bt["fin_reason"],
        "CTA": t["cta_temper"] if temper else t["cta"],
        "CTA_LEAD": t["cta_lead"],
        "CTA_URL": f"/?lang={quote(lang)}&ref={ref}",
        "HOME_URL": f"/?lang={quote(lang)}",
        "OTHERS_TITLE": t["others"],
    }
    html = (STATIC_DIR / "board.html").read_text(encoding="utf-8")
    for key, value in fills.items():
        html = html.replace("{{" + key + "}}", escape(value))
    # ここから下は、上でエスケープ済みの部品を組み立てたもの
    temper_html = ""
    if temper:
        temper_html = (
            f'<section class="card temper"><p class="eyebrow">{escape(t["eyebrow_temper"])}</p>'
            f'<h1>{escape(temper["name"])}</h1><p class="lead">{escape(temper["trait"])}</p>'
            f'<p class="when">{escape(temper["when"])}</p></section>'
        )
    return (html.replace("{{BARS}}", bars).replace("{{TEMPER}}", temper_html).replace("{{OTHERS}}", others)
            .replace("{{ALTERNATES}}", alternates))


# ---- トップページの <head>(言語ごとのタイトル・説明、検索エンジン向けの情報) ----

INDEX_TEXT: dict[str, dict[str, str]] = {
    "": {  # 言語の指定がないとき(リンクのプレビューなど)。英語と日本語を併記
        "html_lang": "en",
        "title": "surf-feel — find your board by feel",
        "description": "Describe the best wave you've ridden, and find the surfboard that fits that feeling. "
                       "気持ちよかった1本から、合うサーフボードを提案します。",
    },
    "ja": {
        "html_lang": "ja",
        "title": "surf-feel — フィールからボードを選ぶ",
        "description": "一番気持ちよかった波を言葉にすると、そのフィールに合うサーフボードとフィンを提案します。無料・登録なし。",
    },
    "en": {
        "html_lang": "en",
        "title": "surf-feel — find your board by feel",
        "description": "Describe the best wave you've ridden. Get a surfboard and fins that fit that feeling. Free, no sign-up.",
    },
    "zh-TW": {
        "html_lang": "zh-TW",
        "title": "surf-feel — 用感覺找衝浪板",
        "description": "把最舒服的那道浪寫下來，推薦符合那個感覺的衝浪板和舵。免費、不用註冊。",
    },
}


def render_index(origin: str = "", lang: str = "", verification: str = "") -> str:
    """トップページの HTML。lang は URL で明示されたときだけ渡す(なければ併記)。"""
    import json
    import re

    t = INDEX_TEXT.get(lang, INDEX_TEXT[""])
    canonical = f"{origin}/" + (f"?lang={quote(lang)}" if lang in LANGS else "")
    extra = [f'<link rel="canonical" href="{escape(canonical)}">',
             f'<meta property="og:url" content="{escape(canonical)}">',
             f'<link rel="alternate" hreflang="x-default" href="{escape(origin)}/">']
    extra += [f'<link rel="alternate" hreflang="{code}" href="{escape(origin)}/?lang={quote(code)}">'
              for code in LANGS]
    if re.fullmatch(r"[A-Za-z0-9_-]{10,100}", verification or ""):
        extra.append(f'<meta name="google-site-verification" content="{verification}">')
    ld = {
        "@context": "https://schema.org", "@type": "WebApplication", "name": "surf-feel",
        "url": canonical, "description": t["description"], "applicationCategory": "SportsApplication",
        "operatingSystem": "Any", "inLanguage": list(LANGS),
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    }
    extra.append('<script type="application/ld+json">'
                 + json.dumps(ld, ensure_ascii=False).replace("<", "\\u003c") + "</script>")
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return (html.replace("{{HTML_LANG}}", t["html_lang"])
            .replace("{{TITLE}}", escape(t["title"]))
            .replace("{{DESCRIPTION}}", escape(t["description"]))
            .replace("{{HEAD_EXTRA}}", "\n".join(extra))
            .replace("{{ORIGIN}}", origin))


def robots_txt(origin: str) -> str:
    return f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {origin}/sitemap.xml\n"


def sitemap_xml(origin: str, board_ids: list[str]) -> str:
    urls = [f"{origin}/"] + [f"{origin}/?lang={quote(code)}" for code in LANGS]
    urls += [board_url(origin, bid, code) for bid in board_ids for code in LANGS]
    body = "".join(f"<url><loc>{escape(u)}</loc></url>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')
