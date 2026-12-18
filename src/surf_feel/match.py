"""マッチングロジック。

1. ユーザーのフィールベクトルと語彙辞書エントリの近傍検索
2. 板ごとに、紐づく語彙のうち最も近い数件との類似度を平均(語彙の件数に左右されない)
3. ボードタイプ自体のフィールプロファイルとの類似度も加味してランキング
4. 波質(自由記述・ホームポイント)とスキルで補正する(ガードレール)

類似度は「中心化コサイン」を使う。6軸はすべて 0〜1 の正の値なので、
生のコサインだとどのベクトル同士も似て見えてしまう。各軸から中心値を引いて
「平均より強い/弱い」の向きで比べることで、ボード間の違いがはっきり出る。
重みは surf-feel-eval の dev セットで調整した値(docs/improvement-log.md 参照)。
"""

from __future__ import annotations

import math

from .dictionary import Board
from .models import BoardMatch, FeelVector, RiderProfile, VocabEntry
from .textutil import term_hits

# ボード自体のフィール類似度と、語彙経由の集計の混合比
BOARD_WEIGHT = 0.4
VOCAB_WEIGHT = 0.6
# 中心化コサインで各軸から引く値(0 なら生のコサイン)
CENTER = 0.3
# 語彙からの得点: 板ごとに「いちばん近い語彙 N 件の類似度の平均」。
# 近い語彙の「数」で票を数えると、蒸留で語彙の多い板(ミッドレングス 189件 など)が
# それだけで勝ってしまう。平均なら語彙の件数に左右されない
VOCAB_TOP_N = 5
# 波質の適性をどれだけ効かせるか(0 で無視、1 で適性値をそのまま掛ける)
WAVE_WEIGHT = 0.6

# 自由記述で板の長さのクラスに触れたら、それ以外のクラスの板を減点する
CLASS_PENALTY = 0.6
CLASS_TERMS: dict[str, list[str]] = {
    "long": ["ロングボード", "ロングで", "ロングでも", "ロングなのに", "9フィート", "9'", "ノーズライド",
             "ハングファイブ", "ハングテン"],
    "mid": ["ミッドレングス", "7フィート"],
    "short": ["ショートボード", "ショートで", "長めのショート", "短い板", "短くて"],
}
# 英語・繁体字中国語の言い方
_CLASS_TERMS_I18N: dict[str, list[str]] = {
    "long": ["longboard", "log", "9ft", "9 ft", "9 foot", "noserid", "nose rid", "hang five",
             "hang ten", "長板", "掛五", "掛十", "9呎", "9 呎", "九呎"],
    "mid": ["midlength", "mid-length", "mid length", "7ft", "7 ft", "7'", "中長板", "中板"],
    "short": ["shortboard", "short board", "step up", "step-up", "短板"],
}


def _zh_alias(text: str) -> str:
    # 「中長板」(ミッドレングス)の中の「長板」(ロングボード)を数えないため
    return text.replace("中長板", "中板")


def length_classes(text: str) -> set[str]:
    text = _zh_alias(text)
    return {
        c for c, terms in CLASS_TERMS.items()
        if any(term_hits(text, t)[0] > 0 for t in terms + _CLASS_TERMS_I18N.get(c, []))
    }


# 自由記述に板の種類が出てきたら、その「気持ちよかった瞬間」を生んだ板として加点する
HINT_BONUS = 0.15
BOARD_TERMS: dict[str, list[str]] = {
    "log": ["ロングボード", "ロングで", "ロングでも", "ロングなのに", "9フィート", "ログ", "ノーズライド",
            "ハングファイブ", "ハングテン", "クロスステップ"],
    "hplongboard": ["ロングボード", "ロングで", "ロングでも", "ロングなのに", "9フィート"],
    "twin": ["ツイン"],
    "fish": ["フィッシュ", "キールフィン"],
    "singlepin": ["シングルフィン", "ピンテール", "70年代"],
    "midlength": ["ミッドレングス", "ミッド", "7フィート"],
    "egg": ["エッグ"],
    "performance": ["ショートボード", "スラスター"],
    "stepup": ["長めのショート", "ステップアップ", "ガン"],
    "groveler": ["短くて幅のある", "浮力のある短い", "小波用"],
    "glider": ["グライダー", "10フィート", "11フィート"],
}


_BOARD_TERMS_I18N: dict[str, list[str]] = {
    "log": ["longboard", "log", "noserid", "nose rid", "hang five", "hang ten", "cross step",
            "cross-step", "9ft", "9 ft", "長板", "掛五", "掛十", "走板", "交叉步", "站板頭",
            "9呎", "9 呎", "九呎"],
    "hplongboard": ["longboard", "9ft", "9 ft", "長板", "9呎", "9 呎", "九呎"],
    "twin": ["twin", "雙舵", "雙鰭"],
    "fish": ["fish", "keel", "魚板", "龍骨"],
    "singlepin": ["single fin", "single-fin", "pintail", "pin tail", "70s", "單舵", "尖尾", "70年代"],
    "midlength": ["midlength", "mid-length", "mid length", "7ft", "7 ft", "7'", "中板"],
    "egg": ["egg", "蛋板"],
    "performance": ["shortboard", "short board", "thruster", "短板", "三舵"],
    "stepup": ["step up", "step-up", "stepup", "gun", "大浪板"],
    "groveler": ["groveler", "groveller", "grovel", "small wave board", "small-wave board", "小浪板"],
    "glider": ["glider", "10ft", "11ft", "10'", "11'", "滑翔板"],
}


def board_hints(text: str) -> set[str]:
    """自由記述で(否定されずに)言及された板の種類。"""
    text = _zh_alias(text)
    return {
        bid for bid, terms in BOARD_TERMS.items()
        if any(term_hits(text, t)[0] > 0 for t in terms + _BOARD_TERMS_I18N.get(bid, []))
    }


# 波質の手がかり語。否定(「掘れない」など)は textutil.term_hits で除外する
WAVE_TERMS: dict[str, list[str]] = {
    "small": ["小波", "スネ", "膝", "ひざ", "腿", "もも", "腰サイズ", "腰くらい", "腰〜", "〜腰", "腰前後",
              "腰の", "たるい", "ゆるい波", "ゆるいポイント", "ほぼ波がない", "波がない", "小さい波",
              "小さくて", "小さな波", "非力", "パワーのない"],
    "medium": ["胸", "肩", "頭サイズ", "頭くらい"],
    "big": ["頭オーバー", "オーバーヘッド", "頭半", "ダブル", "トリプル", "大波", "でかい", "デカい",
            "サイズのある", "サイズアップ", "大きい波"],
    "hollow": ["掘れ", "チューブ", "バレル", "リーフ", "パワフル", "ショアブレイク", "速いドロップ"],
}
# 英語・繁体字中国語。板の長さ(6ft のショートなど)と紛れる「◯ft」単独は入れない
_WAVE_TERMS_I18N: dict[str, list[str]] = {
    "small": ["knee", "waist", "thigh", "ankle", "shin", "small wave", "small surf", "small day",
              "tiny", "weak", "gutless", "mushy", "mush", "1-2ft", "2-3ft", "1-2 ft", "2-3 ft",
              "小浪", "及膝", "及腰", "到腰", "腰高", "大腿", "軟浪", "浪很小", "沒什麼浪", "無力"],
    "medium": ["chest", "shoulder", "head high", "head-high", "3-4ft", "4-5ft", "3-4 ft", "4-5 ft",
               "及胸", "及頭", "一人高"],
    "big": ["overhead", "over head", "big wave", "big surf", "big day", "huge", "massive",
            "6-8ft", "6-8 ft", "過頭", "大浪", "兩倍", "浪很大", "巨浪"],
    "hollow": ["hollow", "barrel", "tube", "reef", "powerful", "shorebreak", "shore break", "slab",
               "pitching", "sucky", "管浪", "捲管", "礁", "有力", "強勁", "岸邊浪"],
}
for _kind, _terms in _WAVE_TERMS_I18N.items():
    WAVE_TERMS[_kind] = WAVE_TERMS[_kind] + _terms


def detect_waves(*texts: str) -> set[str]:
    """自由記述・波質メモから、言及された波質の集合を返す。"""
    found: set[str] = set()
    joined = "\n".join(t for t in texts if t)
    for kind, terms in WAVE_TERMS.items():
        if any(term_hits(joined, t)[0] > 0 for t in terms):
            found.add(kind)
    return _resolve(found)


def detect_waves_with_note(text: str, wave_note: str) -> set[str]:
    """自由記述に波のことが書いてあればそれを優先し、なければ波質メモを使う。

    波質メモは「ホームポイントの波」なので、気持ちよかった日の波とは違うことが多い
    (例: 本文「頭オーバーの速い波」、メモ「膝波ジャンク」)。両方を混ぜると、
    その日の波に合わない板が選ばれる。
    メモは波のことしか書かない欄なので、「腰」単独などの短い語も拾う。
    """
    from_text = detect_waves(text)
    from_note = detect_waves(wave_note)
    if wave_note and term_hits(wave_note, "腰")[0] > 0 and "big" not in from_note:
        from_note.add("small")
    sizes = {"small", "medium", "big"}
    text_sizes, note_sizes = from_text & sizes, from_note & sizes
    if text_sizes and note_sizes and not (text_sizes & note_sizes):
        # サイズが食い違う(本文は頭オーバー、メモは膝など)→ その日の波=本文を信じる
        return from_text
    return _resolve(from_text | from_note)


def _resolve(found: set[str]) -> set[str]:
    # 「腰〜頭」のように幅で書かれたら、両端が混ざるのは自然。big と small が
    # 同時に出たときだけは矛盾なので、より強い big を残す
    if "big" in found and "small" in found:
        found.discard("small")
    return found


def similarity(a: FeelVector, b: FeelVector, center: float = CENTER) -> float:
    """中心化コサイン類似度(-1〜1)。"""
    xa = [x - center for x in a.as_list()]
    xb = [x - center for x in b.as_list()]
    dot = sum(x * y for x, y in zip(xa, xb))
    na = math.sqrt(sum(x * x for x in xa))
    nb = math.sqrt(sum(y * y for y in xb))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def nearest_vocab(
    feel: FeelVector, vocab: list[VocabEntry], top_k: int = 6, center: float = CENTER
) -> list[tuple[VocabEntry, float]]:
    """フィールベクトルに近い語彙エントリを類似度付きで返す。"""
    scored = [(e, similarity(feel, e.feel_axes, center)) for e in vocab]
    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:top_k]


def wave_factor(board: Board, waves: set[str], weight: float = WAVE_WEIGHT) -> float:
    if not waves:
        return 1.0
    fit = sum(board.wave_fit.get(w, 1.0) for w in waves) / len(waves)
    return 1.0 - weight + weight * fit


def rank_boards(
    feel: FeelVector,
    boards: dict[str, Board],
    vocab: list[VocabEntry],
    top_n_vocab: int = VOCAB_TOP_N,
    profile: RiderProfile | None = None,
    text: str = "",
    board_weight: float = BOARD_WEIGHT,
    center: float = CENTER,
    wave_weight: float = WAVE_WEIGHT,
    hint_bonus: float = HINT_BONUS,
    class_penalty: float = CLASS_PENALTY,
) -> list[BoardMatch]:
    """フィールベクトルからボードタイプをランキングする。

    profile / text を渡すと、波質とスキルの補正がかかる。
    """
    # 板ごとに、紐づく語彙との類似度を集める
    per_board: dict[str, list[tuple[float, VocabEntry]]] = {bid: [] for bid in boards}
    for entry in vocab:
        sim = similarity(feel, entry.feel_axes, center)
        for trait in entry.board_traits:
            if trait in per_board:
                per_board[trait].append((sim, entry))
    vocab_scores: dict[str, float] = {}
    vocab_hits: dict[str, list[VocabEntry]] = {}
    for bid, scored in per_board.items():
        top = sorted(scored, key=lambda t: t[0], reverse=True)[: int(top_n_vocab)]
        # 語彙のない板は中立(類似度0 → 0.5)
        mean = sum(s for s, _ in top) / len(top) if top else 0.0
        vocab_scores[bid] = (mean + 1.0) / 2.0
        vocab_hits[bid] = [e for s, e in top if s > 0]
    waves = detect_waves_with_note(text, profile.wave_note if profile else "")
    skill = profile.skill if profile else None
    hints = board_hints(text)
    classes = length_classes(text)

    results: list[BoardMatch] = []
    for bid, board in boards.items():
        # 類似度 -1〜1 を 0〜1 に寄せてから混合する
        board_sim = (similarity(feel, board.feel, center) + 1.0) / 2.0
        score = board_weight * board_sim + (1.0 - board_weight) * vocab_scores[bid]
        if bid in hints:
            score += hint_bonus
        score *= wave_factor(board, waves, wave_weight)
        if skill:
            score *= board.skill_fit.get(skill, 1.0)
        if classes and board.length_class not in classes:
            score *= class_penalty
        results.append(
            BoardMatch(board_id=bid, score=score, matched_expressions=vocab_hits[bid])
        )
    results.sort(key=lambda m: m.score, reverse=True)
    return results
