"""自由記述 → フィール軸ベクトルへの翻訳。

メイン入力は「波乗り体験の中で一番気持ちよかった瞬間」の自由記述。
LLM がそれをフィール6軸のベクトルに翻訳する。

オフライン(APIキーなし・テスト)用に、キーワードベースの簡易翻訳も用意する。
"""

from __future__ import annotations

import os

from .axes import AXIS_INFO, AXIS_KEYS
from .models import FeelVector, VocabEntry
from .textutil import ngram_overlap, term_hits

DEFAULT_MODEL = os.environ.get("SURF_FEEL_MODEL", "claude-opus-5-5")


def _axes_rubric() -> str:
    return "\n".join(
        f"- {k}({AXIS_INFO[k]['label']}): {AXIS_INFO[k]['description']}"
        for k in AXIS_KEYS
    )


TRANSLATE_SYSTEM = f"""あなたはサーフィンのフィーリングを言語化する専門家です。
ユーザーが語る「波乗りで一番気持ちよかった瞬間」の自由記述を読み、
その体験がどのフィール軸に根ざしているかを 0.0〜1.0 でスコアリングしてください。

フィール軸の定義:
{_axes_rubric()}

スコアリングの方針:
- 記述に明確に現れているフィールは 0.7 以上を付ける
- 記述と矛盾するフィール(例: 「何もしないのが最高」なら response)は 0.2 以下に抑える
- 言及がなく判断できない軸は 0.3〜0.5 の中庸に置く
- 「速さ」への言及は、掘れた波の縦の速さなら response、走り続ける速さなら glide に振り分ける
- 全軸を高くしない。体験の核になっている軸を際立たせる
"""


def translate_with_claude(text: str, model: str = DEFAULT_MODEL) -> FeelVector:
    """Claude API で自由記述をフィールベクトルに翻訳する。"""
    import anthropic

    client = anthropic.Anthropic()
    response = client.messages.parse(
        model=model,
        max_tokens=16000,
        system=TRANSLATE_SYSTEM,
        messages=[{"role": "user", "content": text}],
        output_format=FeelVector,
    )
    parsed = response.parsed_output
    if parsed is None:
        raise RuntimeError("フィール軸への翻訳結果を取得できませんでした")
    return parsed


# --- オフライン用の簡易翻訳(キーワード + 語彙辞書の文字n-gram近傍) ---

_KEYWORDS: dict[str, list[str]] = {
    "glide": ["滑り出", "走り続け", "走ってる", "走って", "グライド", "スピードに乗", "一掻き", "ひと掻き",
              "パドルが軽", "楽にパドル", "うねりから", "うねりをつかま", "伸びていく", "推進", "加速",
              "長く乗", "長い波", "乗りつな", "乗り継", "遠くのうねり", "沖で", "楽にテイクオフ",
              "浮力", "走り切", "セクションを抜け", "置いていかれず", "勝手に走", "前に出る", "走れ", "最後まで",
              "ロングライド", "浮遊感", "漂", "波を掴", "波をつかん", "波をつかめ", "波を捕ま", "波をつかま"],
    "flow": ["ターンがつなが", "ターンをつな", "途切れな", "線を描", "線がつなが", "線を引", "リズム",
             "流れるよう", "レールからレール", "連続", "つながる", "つないで", "弧を描", "カービング",
             "大きく曲が", "丸く", "流れ込", "次のターン", "回ターン", "ターンを決", "ターンをきめ",
             "ターンを重ね", "ターンを刻", "何回もターン", "ターンを入れ", "ラウンドハウス"],
    "hold": ["ハイライン", "レールが噛", "レールを入れ", "張り付", "安心感", "レールを差し", "噛んだ",
             "噛み", "ラインをキープ", "ラインを外さ", "ぶれな", "バタつかな", "ドロップ", "ボトムターン",
             "壁に", "一直線"],
    "loose": ["テールが抜け", "ドリフト", "ルース", "滑らせ", "流す", "流して", "レイバック", "遊び",
              "横に滑", "くるっと", "振り回", "テールを流", "フィンが抜け", "抜けて"],
    "response": ["キレ", "クイック", "縦に", "縦の", "リップ", "即座", "反応", "切り返し", "アクション",
                 "蹴った", "当て込", "エアー", "スプレー", "小刻み", "細かく", "鋭く", "返せ", "振って",
                 "パンプ", "カットバック", "向きを変え", "方向を変え"],
    "stillness": ["何もしな", "静か", "静けさ", "ゆっくり", "トリム", "任せ", "ただ立って", "ただ走",
                  "穏やか", "のんびり", "ゆったり", "動かなくて", "眺め", "音が消え", "ノーズ",
                  "ハングファイブ", "クロスステップ", "安定", "気楽", "楽に", "急がな", "急がず",
                  "波の力だけ", "浮遊感", "漂", "動かさず", "動かさな"],
}

# 英語(語幹で書く: glid → glide/gliding)。term_hits が大文字小文字と単語の頭を扱う
_KEYWORDS_EN: dict[str, list[str]] = {
    "glide": ["glid", "speed", "fast", "paddle in", "paddled in", "paddling in", "easy to paddle",
              "caught it early", "catch waves early", "catching waves early", "early entry",
              "long ride", "rode forever", "kept going", "kept running", "keep going", "momentum",
              "carry speed", "carried speed", "carried through", "run down the line",
              "ran down the line", "made the section", "make sections", "outran", "floaty", "float",
              "caught a wave", "caught a good wave", "caught the wave", "catching the wave",
              "accelerat", "picked up speed", "from way out", "out the back", "swell",
              "just running", "just ran", "running a high", "running the high", "running high",
              "running along", "running down the line", "racing down the line", "trimming down",
              "trimming along", "one stroke", "one paddle", "in early", "got in early",
              "forever"],
    "flow": ["flow", "connect", "linked", "linking", "link turns", "smooth", "carv", "arc",
             "rail to rail", "rhythm", "drawn out", "drawn-out", "fluid", "seamless",
             "one turn into", "next turn", "turn after turn", "turns in a row", "several turns",
             "multiple turns", "four turns", "three turns", "string of turns", "strung", "round turn",
             "round, ", "big turns", "big arc", "drawing arcs", "never broke", "didn't break",
             "without a break", "unbroken", "roundhouse", "round house", "round-house"],
    "hold": ["hold", "rail engag", "engaged", "rail locked", "rails locked", "locked into", "locked in the",
             "locked in on", "locked in to", "felt locked in", "lock in the rail", "bite", "bit into", "grip",
             "secure", "confiden", "in control", "high line", "bottom turn", "steep", "late drop",
             "drop", "planted", "solid", "stable at speed", "held the line", "hold the line",
             "drive", "driving", "stuck to the wall", "on my line", "on the line", "didn't wobble",
             "no wobble", "barrel", "tube", "pinned"],
    "loose": ["loose", "skate", "drift", "slid", "tail release", "tail slid", "released",
              "layback", "playful", "free", "fins free", "fins out", "spin", "360", "swing the tail",
              "whip the tail", "snap the tail"],
    "response": ["respons", "snap", "quick", "sharp", "vertical", "lip", "off the top", "cutback",
                 "cut back", "pump", "agile", "whip", "react", "pivot", "tight turn", "pocket",
                 "air", "spray", "punt", "turn on a dime", "change direction", "redirect"],
    "stillness": ["calm", "stillness", "sit still", "stood still", "standing still", "trim",
                  "noserid", "nose rid", "nose-rid", "on the nose", "hang five",
                  "hang ten", "hang 5", "hang 10", "cross step", "cross-step", "walk the board",
                  "walked the board", "walking the board", "relax", "effortless", "peaceful",
                  "mellow", "cruis", "do nothing", "did nothing", "doing nothing", "nothing to do",
                  "quiet", "zen", "slow", "let the board", "just stood", "just standing", "easygoing",
                  "easy-going", "without me doing", "without doing anything", "without having to do",
                  "didn't have to do", "did not have to do", "on its own", "by itself"],
}

# 繁体字中国語(台湾)。簡体字でよく使う字も少し足す
_KEYWORDS_ZH: dict[str, list[str]] = {
    "glide": ["滑行", "速度", "好划", "划水輕鬆", "划一下", "起乘", "早起乘", "很早就",
              "長距離", "一直滑", "一直跑", "滑很遠", "跑很遠", "滑很久", "乘很久", "延伸",
              "推進", "加速", "浮力", "漂浮", "滑出去", "很遠的湧", "遠方的湧", "湧", "抓浪", "抓到浪", "抓到好浪", "追到浪", "衝過",
              "滑行感", "速度感", "一直乘", "越滑越快", "越滑越遠", "越划越快", "衝很遠",
              # 台灣的口語。板子「很會跑」= 推進・滑行
              "很會跑", "會跑", "跑得遠", "滑得遠", "衝得遠", "衝到底", "一路到底", "一路滑到",
              "不掉速", "速度不掉", "不會被丟下", "划兩下", "不用划", "順順地出去", "輕鬆就出去",
              "接得到", "銜接", "下一個浪段"],
    "flow": ["流暢", "連貫", "連續", "順暢", "順順", "一氣呵成", "行雲流水", "弧線", "畫線",
             "畫出", "節奏", "接連", "轉彎連", "連續轉彎", "次轉彎", "個轉彎",
             "一個接一個", "圓圓", "大轉彎", "圓弧", "大弧線", "換到另一邊", "沒有斷", "沒斷",
             "不中斷", "沒有中斷", "流暢感", "流畅", "连续", "连贯", "迴旋", "回旋",
             "連得很順", "接得很順", "轉得很順", "畫弧",
             # 台灣的口語。換邊・轉彎が「切れない」
             "換邊", "左右換邊", "轉彎接轉彎", "一直轉", "連著轉", "不卡", "卡卡的", "頓點",
             "線條順", "順順地轉", "畫圓", "繞圓", "連續換邊", "重心轉移"],
    "hold": ["咬住", "咬浪", "咬水", "吃住", "抓得住", "穩定", "安心", "控制", "高線",
             "底部轉向", "底部轉彎", "陡", "板邊", "壓板邊", "穩穩咬", "走線",
             "咬浪感", "稳定", "浪底迴旋", "浪底回旋", "浪底轉", "壓縮", "壓板", "压缩",
             # 台灣的口語。板邊が「噛む」「離れない」
             "咬得住", "抓地", "抓得牢", "貼著浪壁", "貼在浪壁", "走在浪壁上", "不會晃", "不晃",
             "穩穩的", "撐得住", "壓得住", "線不會跑", "不會跑線", "很紮實"],
    "loose": ["很鬆", "鬆鬆", "板很鬆", "鬆的", "鬆動", "甩尾", "漂移", "側滑", "尾巴滑", "板尾滑", "板尾放", "放掉", "好甩",
              "靈活", "好玩", "自由", "轉一圈", "很松", "尾很活", "尾很飄", "甩出去", "飄出去",
              # 台灣的口語。テールが「抜ける」「遊べる」
              "尾巴很活", "尾很鬆", "扭一下", "甩得開", "放得很鬆", "飄飄的", "滑掉", "轉得開"],
    "response": ["反應", "靈敏", "敏捷", "俐落", "急轉", "垂直", "浪唇", "浪頂", "打浪頂",
                 "打頂", "切回", "回切", "加壓", "水花", "騰空", "空中",
                 "切換", "小轉彎", "浪袋", "反應性", "反应", "灵敏", "上彈", "彈起", "飛起", "飛出",
                 "起飛",
                 # 台灣的口語。「一踩就轉」系
                 "反應很快", "馬上就轉", "一下就轉", "踩下去", "一踩", "很利", "切上去",
                 "打上去", "噴起來", "拉水花", "彈起來", "隨心所欲"],
    "stillness": ["靜", "放鬆", "輕鬆", "悠閒", "慢慢", "平穩", "站著", "什麼都不用做",
                  "不用做什麼", "什麼都不做", "走板", "走到板頭", "站板頭", "板頭",
                  "掛五", "掛十", "交叉步", "享受", "從容", "寧靜感", "静", "放松",
                  "轻松",
                  # 台灣的口語。何もしない・波に任せる
                  "交給浪", "交給板子", "不用出力", "自然就往前", "很安靜", "安靜地", "慢慢晃",
                  "很 chill", "很chill"],
}

# 英単語(cutback・trim など)は英語の表だけに書く。言語をまたいで同じ語があると、
# 中国語の文に英語の技名を混ぜた時に1語を2回数えてしまう
for _extra in (_KEYWORDS_EN, _KEYWORDS_ZH):
    for _axis, _words in _extra.items():
        _KEYWORDS[_axis] = _KEYWORDS[_axis] + [w for w in _words if w not in _KEYWORDS[_axis]]

# 語彙辞書との文字n-gram一致率がこの値以上なら「近い表現」とみなす
VOCAB_OVERLAP_MIN = 0.3
# キーワード由来のスコアと語彙辞書由来のスコアの混合比
VOCAB_BLEND = 0.4


def _keyword_scores(text: str) -> dict[str, float]:
    scores: dict[str, float] = {}
    for axis, words in _KEYWORDS.items():
        pos = neg = 0
        for w in words:
            p, n = term_hits(text, w)
            pos += p
            neg += n
        if pos:
            scores[axis] = min(1.0, 0.3 + 0.3 * pos)
        elif neg:
            scores[axis] = 0.05  # 明示的に退けられた軸
        else:
            scores[axis] = 0.2
    return scores


def _vocab_scores(text: str, vocab: list[VocabEntry]) -> dict[str, float] | None:
    """自由記述に近い語彙表現(文字n-gram)のフィールを加重平均する。"""
    scored = [(ngram_overlap(text, e.expression), e) for e in vocab]
    hits = sorted((t for t in scored if t[0] >= VOCAB_OVERLAP_MIN),
                  key=lambda t: t[0], reverse=True)[:3]
    if not hits:
        return None
    total = sum(w for w, _ in hits)
    return {
        k: sum(w * getattr(e.feel_axes, k) for w, e in hits) / total for k in AXIS_KEYS
    }


# 6軸の最大と最小の差がこれ未満なら「ほとんど読み取れなかった」とみなす
WEAK_SIGNAL_SPREAD = 0.1


def is_weak_signal(feel: FeelVector) -> bool:
    """フィールがほぼ平ら(文章から手がかりを読み取れなかった)かどうか。"""
    values = [getattr(feel, k) for k in AXIS_KEYS]
    return max(values) - min(values) < WEAK_SIGNAL_SPREAD


def _looks_english(text: str) -> bool:
    """英字だけで書かれた記述か(辞書の日本語表現と混ぜないための判定)。"""
    s = str(text or "")
    if any("\u3040" <= c <= "\u30ff" or "\u3400" <= c <= "\u9fff" for c in s):
        return False
    return any(c.isascii() and c.isalpha() for c in s)


def translate_heuristic(text: str, vocab: list[VocabEntry] | None = None) -> FeelVector:
    """キーワード + 語彙辞書による簡易翻訳。テスト・オフライン動作用。

    語彙辞書が育つほど(蒸留・フィードバック)、オフライン翻訳の精度も上がる。
    ただし辞書の表現は日本語(と漢字)なので、英語の記述には混ぜない
    (文字n-gram が意味のない一致になり、フィールが崩れる)。
    """
    scores = _keyword_scores(text)
    if vocab and not _looks_english(text):
        vs = _vocab_scores(text, vocab)
        if vs:
            scores = {
                k: (1 - VOCAB_BLEND) * scores[k] + VOCAB_BLEND * vs[k] for k in AXIS_KEYS
            }
    return FeelVector(**{k: round(min(1.0, max(0.0, v)), 3) for k, v in scores.items()})


def translate(
    text: str,
    offline: bool = False,
    model: str = DEFAULT_MODEL,
    vocab: list[VocabEntry] | None = None,
) -> FeelVector:
    if offline:
        return translate_heuristic(text, vocab=vocab)
    return translate_with_claude(text, model=model)
