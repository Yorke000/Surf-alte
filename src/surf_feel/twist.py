"""「一捻り」の提案。

フィードバックで多かった声: 「提案された板はもう乗っている。別のフィンセッティングや
一捻りが欲しかった」。提案がいまの板と一致するのは、フィールの読み取りが合っている
証拠(答え合わせ)なので、そこで終わらせずに次の一手を出す。

1. フィンで変える: 板の fin_options から、いまのフィンを除き、
   ユーザーのフィールの強い軸に寄せる方向のものを選ぶ
2. 次の一本: いまの板が第1候補と同じなら、ランキングで次に来る別の板
"""

from __future__ import annotations

import re
import unicodedata

from .axes import AXIS_INFO, AXIS_KEYS
from .dictionary import Board
from .i18n import DEFAULT_LANG, axis_label, board_text, fin_option_text, message
from .match import board_hints
from .models import BoardMatch, FeelVector, FinIdea, NextBoard, Twist
from .textutil import term_hits

# フィンの種類 → 自由記述での言い方。上から順に判定し、長い言い方で当たった部分は
# 以降の判定から消す(「ツインキール」を「ツイン」としても数えないため)
# 英語(小文字)と繁体字中国語の言い方も同じ表に並べる
FIN_TERMS: list[tuple[str, list[str]]] = [
    ("2+1", ["サイドバイト付きシングル", "1+2", "2+1", "ワン+", "ワンプラス", "サイドバイト",
             "single fin with side bite", "single with side bite", "single fin+side bite",
             "single+side bite", "side bite", "sidebite", "side-bite", "單舵+側舵", "側舵"]),
    ("keel", ["ツインキール", "キールフィン", "キール", "twin keel", "keel", "龍骨"]),
    ("twin_stab", ["ツイン+スタビ", "ツイン+トレーラー", "ツインスタビ", "スタビ", "トレーラー",
                   "twin+trailer", "twin+stab", "trailer", "stabilizer", "stabiliser", "穩定舵"]),
    ("bonzer", ["ボンザー", "bonzer"]),
    ("quad", ["クアッド", "クワッド", "4フィン", "quad", "4 fin", "four fin", "四舵", "四鰭"]),
    ("thruster", ["スラスター", "トライフィン", "トライ(", "トライで", "トライの", "3フィン",
                  "thruster", "tri fin", "tri-fin", "3 fin", "three fin", "三舵", "三鰭"]),
    ("single", ["シングルフィン", "シングル", "single fin", "single-fin", "single", "單舵", "單鰭"]),
    ("twin", ["ツインフィン", "ツイン", "twin fin", "twin-fin", "twinfin", "twin", "雙舵", "雙鰭"]),
]

FIN_LABELS: dict[str, str] = {
    "single": "シングル",
    "2+1": "2+1(センター+サイドバイト)",
    "twin": "ツイン",
    "keel": "ツインキール",
    "twin_stab": "ツイン+スタビ",
    "thruster": "トライ(スラスター)",
    "quad": "クアッド",
    "bonzer": "ボンザー",
}

# スラスターの小変化はスラスター系として「いまのフィン」と重なる扱いにする
_FIN_FAMILY = {"thruster_small": "thruster", "thruster_big": "thruster"}


def _normalize(text: str) -> str:
    # 全角の数字・記号を半角に、小文字に。空白は英単語どうしの間(single fin)だけ残し、
    # それ以外は除く(「ワン+ 2-6」「１＋２」対策)
    t = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"\s+", lambda m: " " if _between_letters(t, m) else "", t)


def _between_letters(t: str, m: "re.Match[str]") -> bool:
    before = t[m.start() - 1] if m.start() > 0 else ""
    after = t[m.end()] if m.end() < len(t) else ""
    return before.isascii() and before.isalnum() and after.isascii() and after.isalnum()


def detect_fins(text: str) -> set[str]:
    """自由記述で(否定されずに)言及されたフィンの種類。"""
    work = _normalize(text)
    found: set[str] = set()
    for key, terms in FIN_TERMS:
        for term in sorted(terms, key=len, reverse=True):
            if term not in work:
                continue
            if term_hits(work, term)[0] > 0:
                found.add(key)
            work = work.replace(term, "□")
    return found


def detect_current_board(text: str) -> str | None:
    """自由記述から、いま乗っている板の種類を1つに絞れれば返す。"""
    hints = board_hints(text)
    if {"log", "hplongboard"} <= hints:
        hints -= {"hplongboard"}  # 「ロングボード」だけではログ寄りとみなす
    return next(iter(hints)) if len(hints) == 1 else None


def _alignment(shift: dict[str, float], feel: FeelVector) -> float:
    """そのフィン変更が、ユーザーのフィールの強い軸へ寄せる度合い。"""
    vals = [getattr(feel, k) for k in AXIS_KEYS]
    mean = sum(vals) / len(vals)
    return sum(v * (getattr(feel, k) - mean) for k, v in shift.items() if k in AXIS_KEYS)


def _default_fins(board: Board) -> set[str]:
    """板の標準フィン。「シングル または 2+1」のように複数あると、どれに乗っているか
    分からないので何も除外しない(いまのフィンが分かればそちらで除外する)。"""
    keys = detect_fins(board.fin_setup)
    return keys if len(keys) == 1 else set()


def fin_ideas(
    board: Board, feel: FeelVector, exclude: set[str], n: int = 2, lang: str = DEFAULT_LANG
) -> list[FinIdea]:
    options = [
        o for o in board.fin_options
        if o["key"] not in exclude and _FIN_FAMILY.get(o["key"]) not in exclude
    ]
    options.sort(key=lambda o: _alignment(o.get("shift", {}), feel), reverse=True)
    ideas = []
    for o in options[:n]:
        ups = sorted(
            (k for k, v in o.get("shift", {}).items() if v > 0 and k in AXIS_INFO),
            key=lambda k: -o["shift"][k],
        )
        setup, note = fin_option_text(board, o, lang)
        ideas.append(FinIdea(setup=setup, note=note,
                             leans=[axis_label(k, lang) for k in ups[:2]]))
    return ideas


def suggest_twist(
    feel: FeelVector,
    ranked: list[BoardMatch],
    boards: dict[str, Board],
    text: str = "",
    current_board: str | None = None,
    current_fin: str | None = None,
    lang: str = DEFAULT_LANG,
) -> Twist:
    """ランキング結果といまの板・フィンから「一捻り」を組み立てる。"""
    primary = boards[ranked[0].board_id]
    current = current_board if current_board in boards else detect_current_board(text)
    fins_now = {current_fin} if current_fin in FIN_LABELS else detect_fins(text)

    if current == primary.id:
        base = primary
        exclude = fins_now or _default_fins(base)
        nxt = next((m for m in ranked[1:] if m.board_id != current), None)
        headline = message(lang, "twist_same", name=board_text(base, lang)["name"]) or (
            f"いま乗っている{base.name}は、このフィールにちゃんと合っています(答え合わせ)。"
            "同じ板のまま一捻りするなら、フィンを変えるのが一番手軽です。"
        )
        next_board = None
        if nxt:
            nb = boards[nxt.board_id]
            nbt = board_text(nb, lang)
            next_board = NextBoard(
                board_id=nb.id,
                note=message(lang, "twist_next", name=nbt["name"], character=nbt["character"])
                or f"板ごと変えるなら{nb.name}。同じフィールを別の角度から伸ばせます。{nb.character}。",
            )
    elif current:
        base = boards[current]
        exclude = fins_now or _default_fins(base)
        headline = message(lang, "twist_current", name=board_text(base, lang)["name"],
                           primary=board_text(primary, lang)["name"]) or (
            f"いまの{base.name}のままでも、フィンでこのフィールに寄せられます。"
            f"乗り換えるなら第1候補の{primary.name}です。"
        )
        next_board = None
    else:
        base = primary
        exclude = fins_now or _default_fins(base)
        headline = message(lang, "twist_none", name=board_text(primary, lang)["name"]) or (
            f"{primary.name}をすでに持っているなら、フィンを変えるだけでも乗り味に変化をつけられます。"
        )
        next_board = None

    return Twist(
        base_board_id=base.id,
        base_is_current=base.id == current,
        headline=headline,
        fin_ideas=fin_ideas(base, feel, exclude, lang=lang),
        next_board=next_board,
    )
