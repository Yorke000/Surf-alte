"""「一捻り」の提案。

フィードバックで多かった声: 「提案された板はもう乗っている。別のフィンセッティングや
一捻りが欲しかった」。提案がいまの板と一致するのは、フィールの読み取りが合っている
証拠(答え合わせ)なので、そこで終わらせずに次の一手を出す。

1. フィンで変える: 板の fin_options から、いまのフィンを除き、
   ユーザーのフィールの強い軸に寄せる方向のものを選ぶ
2. 次の一本: いまの板が第1候補と同じなら、ランキングで次に来る別の板
"""

from __future__ import annotations

import unicodedata

from .axes import AXIS_INFO, AXIS_KEYS
from .dictionary import Board
from .match import board_hints
from .models import BoardMatch, FeelVector, FinIdea, NextBoard, Twist
from .textutil import term_hits

# フィンの種類 → 自由記述での言い方。上から順に判定し、長い言い方で当たった部分は
# 以降の判定から消す(「ツインキール」を「ツイン」としても数えないため)
FIN_TERMS: list[tuple[str, list[str]]] = [
    ("2+1", ["サイドバイト付きシングル", "1+2", "2+1", "ワン+", "ワンプラス", "サイドバイト"]),
    ("keel", ["ツインキール", "キールフィン", "キール"]),
    ("twin_stab", ["ツイン+スタビ", "ツイン+トレーラー", "ツインスタビ", "スタビ", "トレーラー"]),
    ("bonzer", ["ボンザー"]),
    ("quad", ["クアッド", "クワッド", "4フィン"]),
    ("thruster", ["スラスター", "トライフィン", "トライ(", "トライで", "トライの", "3フィン"]),
    ("single", ["シングルフィン", "シングル"]),
    ("twin", ["ツインフィン", "ツイン"]),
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
    # 全角の数字・記号を半角に、空白を除く(「ワン+ 2-6」「１＋２」対策)
    return "".join(unicodedata.normalize("NFKC", text or "").split())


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


def fin_ideas(board: Board, feel: FeelVector, exclude: set[str], n: int = 2) -> list[FinIdea]:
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
        ideas.append(FinIdea(setup=o["setup"], note=o["note"],
                             leans=[AXIS_INFO[k]["label"] for k in ups[:2]]))
    return ideas


def suggest_twist(
    feel: FeelVector,
    ranked: list[BoardMatch],
    boards: dict[str, Board],
    text: str = "",
    current_board: str | None = None,
    current_fin: str | None = None,
) -> Twist:
    """ランキング結果といまの板・フィンから「一捻り」を組み立てる。"""
    primary = boards[ranked[0].board_id]
    current = current_board if current_board in boards else detect_current_board(text)
    fins_now = {current_fin} if current_fin in FIN_LABELS else detect_fins(text)

    if current == primary.id:
        base = primary
        exclude = fins_now or _default_fins(base)
        nxt = next((m for m in ranked[1:] if m.board_id != current), None)
        headline = (
            f"いま乗っている{base.name}は、このフィールにちゃんと合っています(答え合わせ)。"
            "同じ板のまま一捻りするなら、フィンを変えるのが一番手軽です。"
        )
        next_board = None
        if nxt:
            nb = boards[nxt.board_id]
            next_board = NextBoard(
                board_id=nb.id,
                note=f"板ごと変えるなら{nb.name}。同じフィールを別の角度から伸ばせます。{nb.character}。",
            )
    elif current:
        base = boards[current]
        exclude = fins_now or _default_fins(base)
        headline = (
            f"いまの{base.name}のままでも、フィンでこのフィールに寄せられます。"
            f"乗り換えるなら第1候補の{primary.name}です。"
        )
        next_board = None
    else:
        base = primary
        exclude = fins_now or _default_fins(base)
        headline = (
            f"{primary.name}をすでに持っているなら、フィンを変えるだけでも乗り味に変化をつけられます。"
        )
        next_board = None

    return Twist(
        base_board_id=base.id,
        base_is_current=base.id == current,
        headline=headline,
        fin_ideas=fin_ideas(base, feel, exclude),
        next_board=next_board,
    )
