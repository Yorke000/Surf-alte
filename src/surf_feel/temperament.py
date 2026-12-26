"""サーフ気質: 「合う板」の前に「あなたはこういう人」を返す。

板の答え合わせだけでは発見がない、という声への答え。6軸のうち一番強い軸で
気質を決め、2番目の軸で色を足す。新しい入力は増やさない(フィールの数字だけで決まる)。

書き方の決まり:
- 弱みに見える性質を、海での強みとして言い直す
- 板の話で終わらせず、「いつ・どんな波で」「次の1本で試すこと」まで出す
- 呼び名はサーファーが海で使う言葉にする(詩的な言い回しにしない)
- 1本の文章から読んでいるだけなので、断定しすぎない
"""

from __future__ import annotations

from .axes import AXIS_KEYS
from .i18n import DEFAULT_LANG
from .models import FeelVector
from .translate import is_weak_signal

# 2番目の軸が1番目にこれ以上離されていたら、混ざりとして出さない
BLEND_MIN_RATIO = 0.6

# 気質(一番強い軸ごと): name=呼び名 / trait=性質 / when=合う時間と波 / try_=次の1本で試すこと
TYPES: dict[str, dict[str, dict[str, str]]] = {
    "glide": {
        "ja": {
            "name": "セットを待って長く乗りたい人",
            "trait": "急がない人です。すぐに結果が出なくても平気で、ひとつの流れを長く味わえます。"
                     "だから、波がくれる力をそのまま遠くまで運べます。",
            "when": "セットの間隔が長い、うねりの届いた日。厚くて切れ目の遠い波がいちばん合います。",
            "try_": "次の1本は、ターンを1回減らしてみてください。何もしない区間がどこまで伸びるかを数えます。",
        },
        "en": {
            "name": "The one who waits for the set and rides it long",
            "trait": "You are not in a hurry. You can stay with one line for a long time without needing a result. "
                     "That is why you carry a wave's push further than most.",
            "when": "Swell days with a long wait between sets. Soft, long walls with the section far away suit you best.",
            "try_": "On your next wave, do one turn fewer. Count how long the do-nothing stretch can run.",
        },
        "zh-TW": {
            "name": "等 set 浪、想滑很遠的人",
            "trait": "你不急。不需要馬上有結果，可以把一條線慢慢享受很久。"
                     "所以浪給你的力量，你能帶得比別人遠。",
            "when": "湧浪到了、每組 set 間隔很長的日子。浪壁厚、斷點很遠的浪最適合你。",
            "try_": "下一道浪，少轉一次。數數看什麼都不做的那一段可以延伸多遠。",
        },
    },
    "flow": {
        "ja": {
            "name": "ライン取りとトリムで決めたい人",
            "trait": "区切りより、つながりを大事にする人です。ひとつの技の出来より、全体のリズムが気になります。"
                     "だから、波の速い所と遅い所を自然に行き来できます。",
            "when": "肩の張った、長く走れる波の日。風が弱まる夕方に、同じ波を何本も続けて乗るのが合います。",
            "try_": "次の1本は、いちばん大きいターンの前後だけを意識してください。入りと出を同じ速さでそろえます。",
        },
        "en": {
            "name": "The one who picks the line and holds the trim",
            "trait": "You care about connection more than single moments. The rhythm of the whole wave matters more than one good turn. "
                     "That is why you move between the fast and slow parts of a wave without forcing it.",
            "when": "Days with a long, open shoulder. Evenings when the wind drops, riding wave after wave of the same shape.",
            "try_": "On your next wave, watch only the entry and exit of your biggest turn. Match the speed going in and coming out.",
        },
        "zh-TW": {
            "name": "講究走線和 trim 的人",
            "trait": "比起一個一個的動作，你更在意連貫。整道浪的節奏，比單一個漂亮的轉彎重要。"
                     "所以你能很自然地在浪快的地方和慢的地方之間來回。",
            "when": "浪肩長、可以一直走的日子。傍晚風變小的時候，同一種浪連續騎好幾道最適合。",
            "try_": "下一道浪，只注意最大那個轉彎的前後。進彎和出彎的速度保持一樣。",
        },
    },
    "hold": {
        "ja": {
            "name": "波のフェイスに張り付きたい人",
            "trait": "確かめてから動く、慎重な人です。足元が信じられないと楽しめません。"
                     "だから、力のある波でも慌てず、いちばん深い所に居つづけられます。",
            "when": "サイズが上がった日や、掘れる波の日。潮が引いて波が立つ時間に本領が出ます。",
            "try_": "次の1本は、いつもより板ひとつ分だけ高い所を走ってください。レールが噛む感触が変わる場所を探します。",
        },
        "en": {
            "name": "The one who sticks to the face",
            "trait": "You check before you move. You cannot enjoy a wave unless you trust what is under your feet. "
                     "That is why you stay calm in powerful surf and hold the deepest part of the wave.",
            "when": "Days with more size, or hollow waves. The dropping tide, when the wave stands up, brings out your best.",
            "try_": "On your next wave, ride one board-width higher than usual. Find where the rail starts to bite differently.",
        },
        "zh-TW": {
            "name": "想緊貼浪壁的人",
            "trait": "你是確認過才行動的謹慎型。腳下不可靠，就沒辦法享受。"
                     "所以浪有力的時候你也不慌，能一直待在最深的位置。",
            "when": "浪變大的日子、比較捲的浪。退潮浪站起來的時段，最能發揮。",
            "try_": "下一道浪，比平常高一個板寬的位置走。找找看板邊咬浪的感覺在哪裡開始不一樣。",
        },
    },
    "loose": {
        "ja": {
            "name": "テールを抜いて遊びたい人",
            "trait": "決まった形に飽きやすい人です。正解より、予想外のことが起きる方が楽しい。"
                     "だから、小さくて力のない波でも、自分で遊びを見つけられます。",
            "when": "腰から胸の、気楽な波の日。仲間と入る昼の時間や、少し風が入った面でも楽しめます。",
            "try_": "次の1本は、わざと後ろ足を少し前に置いてください。テールが抜ける手前の感触を探します。",
        },
        "en": {
            "name": "The one who slides the tail for fun",
            "trait": "You get bored with fixed shapes. A surprise is more fun for you than the correct answer. "
                     "That is why you find something to play with even in small, weak surf.",
            "when": "Easy waist-to-chest days. Midday sessions with friends, even with a little wind on the face.",
            "try_": "On your next wave, set your back foot a little further forward on purpose. Feel for the moment just before the tail lets go.",
        },
        "zh-TW": {
            "name": "想甩板尾玩的人",
            "trait": "固定的形式你很快就膩了。比起標準答案，意料之外的事更好玩。"
                     "所以浪小、沒力的時候，你也能自己找到樂趣。",
            "when": "腰到胸、輕鬆的浪。和朋友一起下水的中午，就算有點風也能玩得開心。",
            "try_": "下一道浪，故意把後腳往前站一點。找找看板尾快要滑出去之前的那個感覺。",
        },
    },
    "response": {
        "ja": {
            "name": "クイックに切り返したい人",
            "trait": "感じたらすぐ動く人です。待つのは少し苦手で、じっとしていると落ち着きません。"
                     "だから、波が一瞬だけ見せる隙を、誰より早くつかめます。",
            "when": "速く崩れる波や、セクションが次々に来る日。集中が切れない、短めの1ラウンドが合います。",
            "try_": "次の1本は、動く前に一拍だけ待ってください。待った分だけターンが深くなるかを確かめます。",
        },
        "en": {
            "name": "The one who wants quick, snappy turns",
            "trait": "You move the moment you feel something. Waiting is hard, and sitting still makes you restless. "
                     "That is why you reach the brief openings a wave gives before anyone else.",
            "when": "Fast-breaking waves and days when sections keep coming. Short sessions that keep your focus sharp.",
            "try_": "On your next wave, wait one beat before you move. See whether the turn goes deeper for the wait.",
        },
        "zh-TW": {
            "name": "想俐落轉向的人",
            "trait": "你一有感覺就動。不太會等，靜下來反而不自在。"
                     "所以浪只露出一下的空隙，你比誰都早抓到。",
            "when": "崩得快的浪、一段接一段來的日子。短一點、專注力不會斷的一場最適合。",
            "try_": "下一道浪，動之前多等一拍。確認看看等了之後，轉彎有沒有變得更深。",
        },
    },
    "stillness": {
        "ja": {
            "name": "朝日を浴びて波に乗りたい人",
            "trait": "繊細で、内側に向く人です。にぎやかな場所では疲れやすい。"
                     "だから、水面や風の小さな変化に誰より早く気づき、いちばん静かな場所に先に居られます。",
            "when": "夜明けの、風が止まる時間。小さくて面のきれいな波の日。波待ちの時間もサーフィンのうちです。",
            "try_": "次の1本は、立ったあと3秒、何もしないでください。板が勝手に行きたがる方向を感じます。",
        },
        "en": {
            "name": "The one who surfs into the sunrise",
            "trait": "You are sensitive and turned inward. Busy places wear you out. "
                     "That is why you notice small shifts in the water and wind first, and get to the quietest spot before anyone.",
            "when": "Dawn, when the wind stops. Small, clean-faced days. For you, the waiting is part of the surfing.",
            "try_": "On your next wave, do nothing for three seconds after you stand. Feel where the board wants to go on its own.",
        },
        "zh-TW": {
            "name": "想迎著朝陽衝浪的人",
            "trait": "你很細膩，比較向內。人多熱鬧的地方容易累。"
                     "所以水面和風的一點點變化，你比誰都早發現，也能先到最安靜的位置。",
            "when": "天剛亮、風停下來的時段。浪小、浪面乾淨的日子。等浪的時間，對你來說也是衝浪。",
            "try_": "下一道浪，站起來之後三秒什麼都不做。感覺板子自己想往哪裡去。",
        },
    },
}

# 2番目の軸が足す色(一文)
BLENDS: dict[str, dict[str, str]] = {
    "glide": {
        "ja": "そこに、長く滑りつづけたい気持ちが混ざっています。",
        "en": "Mixed in is a wish to keep gliding for a long way.",
        "zh-TW": "裡面還混著想一直滑下去的心情。",
    },
    "flow": {
        "ja": "そこに、動きを途切れさせたくない気持ちが混ざっています。",
        "en": "Mixed in is a wish to keep the movement unbroken.",
        "zh-TW": "裡面還混著不想讓動作中斷的心情。",
    },
    "hold": {
        "ja": "そこに、足元を信じていたい気持ちが混ざっています。",
        "en": "Mixed in is a need to trust what is under your feet.",
        "zh-TW": "裡面還混著想相信腳下的心情。",
    },
    "loose": {
        "ja": "そこに、少し崩して遊びたい気持ちが混ざっています。",
        "en": "Mixed in is an urge to loosen things up and play.",
        "zh-TW": "裡面還混著想放鬆一點、玩一下的心情。",
    },
    "response": {
        "ja": "そこに、感じたらすぐ動きたい気持ちが混ざっています。",
        "en": "Mixed in is an urge to move the moment you feel it.",
        "zh-TW": "裡面還混著一有感覺就想動的心情。",
    },
    "stillness": {
        "ja": "そこに、何もしない時間を味わいたい気持ちが混ざっています。",
        "en": "Mixed in is a wish to enjoy the time when you do nothing.",
        "zh-TW": "裡面還混著想享受什麼都不做的時間的心情。",
    },
}


def read_temperament(feel: FeelVector, lang: str = DEFAULT_LANG) -> dict | None:
    """フィールから気質カードの中身を作る。手がかりが弱い文章には出さない。"""
    if is_weak_signal(feel):
        return None
    first, second = feel.dominant_axes(2)
    top = getattr(feel, first)
    if top <= 0:
        return None
    if lang not in TYPES[first]:
        lang = DEFAULT_LANG
    card = dict(TYPES[first][lang])
    blend = ""
    if getattr(feel, second) >= top * BLEND_MIN_RATIO:
        blend = BLENDS[second][lang]
    return {
        "key": first,
        "blend_key": second if blend else None,
        "name": card["name"],
        "trait": card["trait"],
        "blend": blend,
        "when": card["when"],
        "try": card["try_"],
    }


assert set(TYPES) == set(AXIS_KEYS) == set(BLENDS)
