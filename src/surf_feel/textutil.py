"""日本語の自由記述を扱う小さなユーティリティ。

オフライン翻訳と波質の検出で共有する。否定(「掘れない」「キレはいらない」
「キレより流す」)を拾えないと、言及された語がそのまま加点されてしまうため、
語の直後・直前の否定や比較の表現をここでまとめて判定する。
"""

from __future__ import annotations

import re

# 語の直後に来たら否定とみなす表現
_NEG_AFTER = (
    "ない", "なく", "なかっ", "ません", "ずに", "ず、", "ず。", "いらな", "要らな", "不要",
    "じゃな", "ではな", "より", "よりも",
    "が苦手", "は苦手", "は求めてな", "はなく", "は必要な", "は別に",
    # 繁体字中国語(「速度不夠」=スピードが足りない)
    "不夠", "不足", "不太", "不好", "不行",
)
# 「Aより B」のように A を退ける比較表現は直後に来るので _NEG_AFTER に含めている。
# 語の直前に来たら否定とみなす表現(中国語の「不/沒」も直前に来る: 「不穩定」「沒有速度」)
_NEG_BEFORE = ("ノー", "脱", "非", "不", "沒", "没", "沒有", "不太", "不夠")

_AFTER_WINDOW = 6

# 英語: 直前の数語にこれがあれば否定(「not loose」「didn't need speed」「no hold」)
_EN_NEG_WORDS = {
    "not", "no", "never", "without", "less", "lack", "lacked", "lacking",
    "don't", "didn't", "doesn't", "isn't", "wasn't", "won't", "can't", "couldn't",
    "dont", "didnt", "doesnt", "isnt", "wasnt", "cant", "couldnt",
}
_EN_NEG_LOOKBACK = 3
# 英語で、語の途中の一致を避けたい短い語(log が blog/logged に当たらないように)
_EN_WHOLE_WORDS = {"log", "logs", "egg", "gun", "mid", "air", "fun", "fin", "fins", "run", "arc"}


def _is_ascii_word(term: str) -> bool:
    return term.isascii() and any(c.isalpha() for c in term)


def _en_negated(text: str, i: int) -> bool:
    words = re.findall(r"[a-z']+", text[max(0, i - 40): i])
    return any(w in _EN_NEG_WORDS for w in words[-_EN_NEG_LOOKBACK:])


def term_hits(text: str, term: str) -> tuple[int, int]:
    """text 中の term の出現を (肯定の数, 否定の数) で返す。

    英語の語は大文字小文字を区別せず、単語の頭からの一致だけを数える
    (rail が trail に当たらない)。glid のような語幹は glide/gliding にも当たる。
    """
    pos = neg = 0
    start = 0
    english = _is_ascii_word(term)
    if english:
        text, term = text.lower(), term.lower()
    while True:
        i = text.find(term, start)
        if i < 0:
            break
        if english:
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + len(term): i + len(term) + 1]
            if (prev.isascii() and prev.isalnum()) or (
                term in _EN_WHOLE_WORDS and nxt.isascii() and nxt.isalpha() and nxt != "s"
            ):
                start = i + len(term)
                continue
            if _en_negated(text, i):
                neg += 1
            else:
                pos += 1
            start = i + len(term)
            continue
        after = text[i + len(term): i + len(term) + _AFTER_WINDOW]
        before = text[max(0, i - 2): i]
        # 直後の助詞(は/が/を/も)を1文字だけ読み飛ばして否定表現を探す
        stripped = after[1:] if after[:1] in ("は", "が", "を", "も") else after
        negated = (
            any(after.startswith(n) for n in _NEG_AFTER)
            or any(stripped.startswith(n) for n in _NEG_AFTER)
            or any(before.endswith(n) for n in _NEG_BEFORE)
        )
        if negated:
            neg += 1
        else:
            pos += 1
        start = i + len(term)
    return pos, neg


def char_ngrams(text: str, n: int = 2) -> set[str]:
    """文字 n-gram の集合。記号・空白は落とす。"""
    cleaned = "".join(ch for ch in text if ch.isalnum())
    return {cleaned[i: i + n] for i in range(len(cleaned) - n + 1)}


def ngram_overlap(a: str, b: str, n: int = 2) -> float:
    """b(語彙表現)のうち a(自由記述)と共有する n-gram の割合。"""
    gb = char_ngrams(b, n)
    if not gb:
        return 0.0
    return len(gb & char_ngrams(a, n)) / len(gb)
