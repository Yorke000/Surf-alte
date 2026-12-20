"""「一捻り」の提案。

フィードバックで多かった声: 「提案された板はもう乗っている。別のフィンセッティングや
一捻りが欲しかった」。提案がいまの板と一致するのは、フィールの読み取りが合っている
証拠(答え合わせ)なので、そこで終わらせずに次の一手を出す。

1. フィンで変える: 板の fin_options から、いまのフィンを除き、
   ユーザーのフィールの強い軸に寄せる方向のものを選ぶ
2. 次の一本: いまの板が第1候補と同じなら、ランキングで次に来る別の板

いまの板が第1候補と同じ人(mode="same")は、自分の板も気持ちいい瞬間も分かっている人。
その人に答え合わせだけを返しても面白くない(公開版の評価「いまの板でできているのに、なぜ替える?」がきっかけ)。
買い替えを勧めず、サーフィンがもっと楽しくなる切り口を「発見」として出す:
  - 同じ板のまま深める(フィン)
  - 同じ瞬間を別の板で: 同じフィールを別の形で出す板。借りて乗るだけで、いまの板の良さの輪郭が分かる
  - まだ知らない気持ちよさ: 本人のフィールで一番弱い軸が強い板。味わってから戻ると、得意な感覚が鮮明になる
"""

from __future__ import annotations

import re
import unicodedata

from .axes import AXIS_INFO, AXIS_KEYS
from .dictionary import Board
from .i18n import DEFAULT_LANG, axis_label, board_text, fin_option_text, message
from .match import board_hints
from .models import BoardMatch, Discovery, FeelVector, FinIdea, NextBoard, Twist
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


# 本人のフィールで「弱い軸」とみなす幅(最小値からこの差まで)
WEAK_AXIS_MARGIN = 0.05


def _contrast_board(
    feel: FeelVector, boards: dict[str, Board], current: Board, exclude: set[str]
) -> tuple[Board, str] | None:
    """本人のフィールで弱い軸が強く出て、しかもいまの板とは性格が離れている板と、その軸。
    (ログに乗る人にグライダーを出しても「隣の板」で発見にならない)"""
    low = min(getattr(feel, k) for k in AXIS_KEYS)
    weak = [k for k in AXIS_KEYS if getattr(feel, k) <= low + WEAK_AXIS_MARGIN]
    if len(weak) == len(AXIS_KEYS):  # 平ら(読み取れていない)なら出さない
        return None
    best = None
    for b in boards.values():
        if b.id in exclude:
            continue
        axis = max(weak, key=lambda k: getattr(b.feel, k))
        score = (sum(getattr(b.feel, k) for k in weak) / len(weak) + getattr(b.feel, axis)
                 - current.feel.cosine(b.feel))
        if best is None or score > best[0]:
            best = (score, b, axis)
    return (best[1], best[2]) if best else None


def _discoveries(
    feel: FeelVector, ranked: list[BoardMatch], boards: dict[str, Board], current: Board, lang: str
) -> list[Discovery]:
    dom = axis_label(feel.dominant_axes(1)[0], lang)
    cur = board_text(current, lang)["name"]
    found: list[Discovery] = []
    nxt = next((m for m in ranked[1:] if m.board_id != current.id), None)
    if nxt:
        nb = board_text(boards[nxt.board_id], lang)
        found.append(Discovery(
            kind="same_moment", board_id=nxt.board_id,
            title=message(lang, "disc_same_title") or "同じ瞬間を、別の板で",
            body=message(lang, "disc_same_body", name=nb["name"], dom=dom,
                         character=nb["character"], cur=cur)
            or (f"{nb['name']}に乗ると、あなたの{dom}が別の形で現れます。{nb['character']}。"
                f"買い替えではなく、借りて1ラウンド乗るだけでも、いまの{cur}の良さの輪郭がはっきりします。"),
        ))
    exclude = {current.id} | {d.board_id for d in found}
    contrast = _contrast_board(feel, boards, current, exclude)
    if contrast:
        cb, axis = contrast
        cbt = board_text(cb, lang)
        weak = axis_label(axis, lang)
        found.append(Discovery(
            kind="contrast", board_id=cb.id,
            title=message(lang, "disc_contrast_title", weak=weak) or f"まだ知らない気持ちよさ: {weak}",
            body=message(lang, "disc_contrast_body", dom=dom, weak=weak, name=cbt["name"],
                         character=cbt["character"], cur=cur)
            or (f"{dom}を知っているあなたが、まだ深く触れていないのが{weak}です。"
                f"{cbt['name']}は、ちょうどその側にある板。{cbt['character']}。"
                f"一度味わってから{cur}に戻ると、{dom}がもっと鮮明になります。"),
        ))
    return found


def suggest_twist(
    feel: FeelVector,
    ranked: list[BoardMatch],
    boards: dict[str, Board],
    text: str = "",
    current_board: str | None = None,
    current_fin: str | None = None,
    lang: str = DEFAULT_LANG,
    infer_current: bool = True,
) -> Twist:
    """ランキング結果といまの板・フィンから「一捻り」を組み立てる。

    infer_current=False なら、文章から「いまの板」を推測しない(例文ボタンの文章は本人の板ではない)。
    """
    primary = boards[ranked[0].board_id]
    if current_board in boards:
        current = current_board
    else:
        current = detect_current_board(text) if infer_current else None
    fins_now = {current_fin} if current_fin in FIN_LABELS else detect_fins(text)

    if current == primary.id:
        mode = "same"
        base = primary
        exclude = fins_now or _default_fins(base)
        headline = message(lang, "twist_same", name=board_text(base, lang)["name"]) or (
            f"答え合わせはもう済んでいます。いまの{base.name}が、この瞬間にいちばん合う板です。"
            "買い替える必要はありません。ここからは、その気持ちよさを深める切り口を。"
        )
        next_board = None
        discoveries = _discoveries(feel, ranked, boards, base, lang)
    elif current:
        mode = "current"
        discoveries = []
        base = boards[current]
        exclude = fins_now or _default_fins(base)
        headline = message(lang, "twist_current", name=board_text(base, lang)["name"],
                           primary=board_text(primary, lang)["name"]) or (
            f"いまの{base.name}のままでも、フィンでこのフィールに寄せられます。"
            f"乗り換えるなら第1候補の{primary.name}です。"
        )
        next_board = None
    else:
        mode = "none"
        discoveries = []
        base = primary
        exclude = fins_now or _default_fins(base)
        headline = message(lang, "twist_none", name=board_text(primary, lang)["name"]) or (
            f"{primary.name}をすでに持っているなら、フィンを変えるだけでも乗り味に変化をつけられます。"
        )
        next_board = None

    return Twist(
        mode=mode,
        base_board_id=base.id,
        base_is_current=base.id == current,
        headline=headline,
        fin_ideas=fin_ideas(base, feel, exclude, lang=lang),
        next_board=next_board,
        discoveries=discoveries,
    )
