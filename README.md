# surf-feel — サーフボード・フィール提案アプリ

**言語化できないフィーリングを言語化し、それに合うボードを提案する**アプリ。

浮力計算ベースの従来型ボードセレクター(if文的ロジック)ではなく、判断の主語を「フィール」に置く。浮力・長さ・厚みは結果として出す。「浮力の余り=悪」ではなく「浮力の余りはグライドの原資」と再定義する。

詳細な設計は [docs/spec.md](docs/spec.md) を参照。

## 仕組み

```
「一番気持ちよかった瞬間」の自由記述
  ↓ LLM(Claude API)がフィール6軸ベクトルに翻訳
  ↓ 蒸留済みフィール語彙辞書との近傍検索
  ↓ 語彙に紐づくボード特性を集計してランキング
  ↓ 補助入力(体重・スキル・入水頻度)で浮力レンジを補正(ガードレール)
  ↓ LLMが辞書の語彙を参照して「自分の言葉で」提案文を生成
```

### フィール軸(6項目)

| 軸 | 説明 |
|---|---|
| グライド感 | パドル一掻きで滑り出す、波のパワーを溜めて走る感覚 |
| フロー感 | ターンとターンが途切れない、線がつながる感覚 |
| ホールド感 | ハイラインを張ってレールが噛んでいる安心感 |
| ルース感 | テールが抜ける遊び、ドリフトの気持ちよさ |
| 反応性 | 足元で即座に向きが変わるキレ |
| 静けさ | 板の上で何もしなくていい感覚 |

## セットアップ

```bash
pip install -e .
ant auth login                       # ブラウザでサインイン(APIキー不要)。または export ANTHROPIC_API_KEY=sk-ant-...
                                     # どちらも無ければ --offline で動く
```

## 使い方

```bash
# ワンショット
surf-feel --text "頭サイズのハイラインをただ走ってるだけで最高だった" \
          --weight 68 --skill intermediate --freq weekly

# 対話モード
surf-feel

# APIキーなしで試す(キーワード翻訳+テンプレート生成)
surf-feel --text "テールが抜けてドリフトするのが気持ちいい" --offline

# いまの板とフィンを伝えると「一捻り」が具体的になる
surf-feel --text "ハイラインをキープしながら浮遊感" --board midlength --fin 2+1
```

### Webフォーム

```bash
surf-feel-web              # http://localhost:8765
surf-feel-web --port 8000 --offline
surf-feel-web --lan        # 同じ Wi-Fi の iPhone からも開く(表示されるアドレスを iPhone の Safari で開く)
```

自由記述と補助入力を1画面で受け付け、フィール6軸の可視化・第1/第2候補・使い分けまで表示する。追加依存なし(標準ライブラリのHTTPサーバー+静的HTML)。

出力: フィール6軸の言語化 → 第1候補・第2候補のボードタイプ、フィンセットアップと選定理由、推奨ボリューム(L)・長さ・幅・厚みのレンジ、使い分けの提案、**一捻り**。

**一捻り**: 提案がいま乗っている板と同じなら、それは「フィールの読み取りが合っている」答え合わせ。
そこで終わらせず、(1) 同じ板のままフィンを変える案(いまのフィンは除き、あなたのフィールの強い軸に
寄せる順)と、(2) 板ごと変えるなら次の一本、を出す。いまの板・フィンはフォームで選ぶか、
自由記述に「ワン+2のミッドレングス」のように書けば読み取る。フィンの代替案は `data/boards.json` の
`fin_options`(`shift` = フィール軸がどちらに動くか)。

### 公開版(みんなにフィードバックをもらう)

```bash
surf-feel-web --public   # ホスティング先で動かす。ローカルでは使わない
```

- 翻訳は常にオフライン(簡易翻訳)。利用されても Claude API の料金はかからない
- フィードバックは **非公開の別リポジトリ**(`Yorke000/surf-feel-feedback` の main)に、
  1件1ファイル(`data/feedback/public/*.json`)で保存される。このリポジトリは公開なので、
  知らない人の文章をここには置かない
- 接続元ごとに 10分あたり 提案30回・フィードバック10回まで。自由記述は2000字まで
- 画面に「入力内容は改善のために保存する。名前やメールアドレスは集めない」と表示する
- 設定は `render.yaml`(Render の Blueprint)。必要な環境変数:
  `SURF_FEEL_GITHUB_TOKEN`(保存先リポジトリの Contents に書き込めるトークン)、
  `SURF_FEEL_GITHUB_REPO`(保存先)、`SURF_FEEL_FEEDBACK_BRANCH`(保存先のブランチ)、
  任意で `SURF_FEEL_STATS_BRANCH`(集計のブランチ、既定 `stats`)
- **眠りについて**: Render の無料プランは、15分アクセスがないと眠る。眠っているときに人が来ると、
  Render の「Application loading」という画面が出て、15秒ほどで開く(2026-12-18 実測。エラーにはならない)。
  眠らせないには、外部の死活監視サービス(UptimeRobot など)から `/healthz` を5分おきに叩くか、
  Render を有料プランにする。`.github/workflows/keepalive.yml` は予備で、GitHub の定期実行は
  5分おきの設定でも10時間に2回しか動かなかったので、当てにしない

集まったフィードバックを取り込んで学習する(保存先は非公開リポジトリにする。下記):

```bash
git clone https://github.com/Yorke000/surf-feel-feedback ../surf-feel-feedback   # 初回だけ
git -C ../surf-feel-feedback pull
mkdir -p data/feedback/public
cp ../surf-feel-feedback/data/feedback/public/*.json data/feedback/public/
surf-feel-learn
```

**知らない人の文章は、このリポジトリに入れない。** `data/feedback/public/` と、そこから作る
`data/eval_cases_public.json` は `.gitignore` 済みで、手元の評価・学習にだけ使う。
コミットするのは、そこから分かった改善(キーワードや重み)だけ。記録や改善ログにも原文は引用しない。

### 広げる仕組み(シェア・検索・集計)

- **結果のシェア**: 提案の下に「この結果をシェア」(X / LINE / Threads / Facebook / リンクをコピー、
  対応端末では OS の共有メニュー)。リンク先は `/b/<ボードID>?lang=..&f=<6軸の数字>` で、
  **書いた文章は含めない**(板の種類と6軸の値だけ)。貼ると板の名前入りの画像が出る
  (`static/og/<ボードID>.<言語>.png`、11種 × 3言語)
- **ボードページ** `/b/<ボードID>`: シェアの着地ページ兼、検索エンジン向けのボード紹介。
  「自分のフィールでも試す」ボタンでトップへ戻る
- **検索エンジン向け**: `/robots.txt`、`/sitemap.xml`、canonical / hreflang、言語ごとのタイトルと説明
  (`?lang=` 付きのURL)。Google Search Console の確認コードは環境変数 `SURF_FEEL_SITE_VERIFICATION` に入れる
- **アクセス集計**(公開版のみ、`stats.py`): 回数だけを数え、15分おきに保存先リポジトリの
  `stats` ブランチの `data/stats/<日付>.json` に足し込む(日付は日本時間)。
  IPアドレスや書かれた文章は保存しない。数えるもの: 人数・表示・提案・評価・シェア、
  それぞれの言語と経路(`?ref=` またはリンク元のホスト名)。検索エンジンや curl は `bot.*` に分ける
- **経路のタグ**: 投稿に貼るURLに `?ref=x` `?ref=threads` のように付けると、どの投稿が効いたか分かる
  (英小文字・数字・`-`・`_`、24文字まで)。シェアボタンのリンクには自動で `ref=s-x` などが付く
- `/healthz`: 眠らせないためのアクセス先(集計に入らない)
- **例文ボタン**: 入力欄の下に「迷ったら、近いものを選んで書き足してください」と5つの例文
  (グライド・ターンのつながり・テールが抜ける・リップ・ノーズ)。押すと入力欄に入り、書き足せる。
  例文は `data/examples.json`(3言語、`target` はその文で第1候補になるべき板)。
  集計では、押された例文 `example.<key>`、例文のまま送った提案 `propose.example.<key>`、
  自分で書いた提案 `propose.own` を数える。例文のままの評価は本人の言葉ではないので、
  `surf-feel-learn` は評価セットに入れない。例文を変えたら `pytest tests/test_examples.py` を通す

集計を読む:

```bash
git -C ../surf-feel-feedback fetch origin stats
git -C ../surf-feel-feedback worktree add ../surf-feel-stats origin/stats   # 初回だけ
python -m surf_feel.stats ../surf-feel-stats/data/stats
```

### 言語(日本語・英語・繁体字中国語)

- 画面はブラウザの言語で自動的に切り替わる(日本語 / English / 繁體中文)。右上で変更でき、
  `?lang=en` `?lang=zh-TW` を付けたURLで共有もできる。日本語・中国語以外の人には英語で表示
- 自由記述は英語・繁体字中国語でも読める(`translate.py` の `_KEYWORDS_EN` / `_KEYWORDS_ZH`、
  波・板の種類・フィンの言い方は `match.py` / `twist.py`)
- 判断(ランキング・一捻り)は言語によらず同じ。表示する文字だけを `i18n.py` と
  `data/i18n/boards.<lang>.json` で差し替える
- 評価: `data/eval_cases_i18n.json`(test の25件を英語・中国語のサーファーの書き方で訳したもの)。
  `surf-feel-eval` の `en` / `zh` 行に出る

### ボードタイプ(11種)

フィッシュ / ツイン / ミッドレングス / パフォーマンスショート / グライダー / シングルフィンログ /
エッグ / 小波用ハイブリッド(グロベラー) / ステップアップ(大波用ショート) /
シングルフィン・ピンテール(70sスタイル) / パフォーマンスロング

各ボードは「フィールプロファイル(6軸)」に加えて、波質ごとの適性(`wave_fit`)、スキル別の補正(`skill_fit`)、
長さのクラス(`length_class`)を持つ(`data/boards.json`)。自由記述やホームポイント欄に
「膝腰」「頭オーバー」「掘れた」などが出ると波質で、「ロングボードで」「ツインで」などが出ると板の種類で補正する。
「掘れない」「キレはいらない」「キレより流す」のような否定・比較も読み取る。

## 自己改善ループ(評価 → チューニング → フィードバック学習)

```
 ┌─ surf-feel-web で提案 ──→ 「この提案、しっくりきましたか？」に回答
 │                               ↓ data/feedback/feedback.jsonl に保存
 │   surf-feel-learn ──→ 正解つきの評価ケース(eval_cases_feedback.json)を生成
 │                    └→ ボードのフィールを利用者の傾向へ少し寄せた候補を作り、
 │                       surf-feel-eval で悪化しないときだけ採用(learned_boards.json)
 └─ surf-feel-eval --tune で重みを再調整(dev で選び、test で確認)
```

```bash
surf-feel-eval              # 評価セット(dev 25件 / test 25件 + フィードバック)の top-1 / top-2 精度
surf-feel-eval --failures   # 外したケースを表示
surf-feel-eval --online     # Claude 翻訳で評価(結果は data/eval_feel_online.json に保存し、次回は使い回す)
surf-feel-eval --cached     # 保存済みの Claude 翻訳で評価(API なし)
surf-feel-eval --tune       # マッチングの重みを dev でグリッドサーチ
surf-feel-learn --dry-run   # フィードバックから何を学ぶかを確認
surf-feel-learn             # 学習して、精度が落ちなければ採用
```

学習結果は `data/learned_boards.json` に入る。消せば `boards.json` の初期値に戻る。
改善の経緯と数値は [docs/improvement-log.md](docs/improvement-log.md)。

## 語彙の蒸留パイプライン(RAGではない)

元記事をそのまま格納・引用するのではなく、**語彙の蒸留**方式を採用している。

- ストレージに残るのは元テキストではなく、抽出済みのフィール語彙辞書(`data/vocab_seed.json` / `data/vocab_distilled.json`)
- 抽出時に表現を言い換えて再構成するため、元記事の文章表現が辞書に残らない
- 元ソースは蒸留処理後に破棄できる(`--purge-raw`)

```bash
pip install yt-dlp
export ANTHROPIC_API_KEY=sk-ant-...

# 1. 字幕収集
#    収集元リスト(日本語・英語の検索ワードとURL)をまとめて取る。取得済みの動画は archive.txt で飛ばす
python distill/fetch_subtitles.py --sources distill/sources.txt
#    単一チャンネルだけ取る例(Phase 1 で使った Needessentials)
python distill/fetch_subtitles.py --channel "https://www.youtube.com/@needessentials./videos" --limit 20

# 2. 投入前にチャンク数と概算コストを確認(API不要)
python distill/distill.py estimate

# 3a. バッチ処理で抽出(50%オフ、完了まで最大1時間程度)
python distill/distill.py submit
python distill/distill.py collect --purge-raw   # 直前のバッチを回収→辞書マージ→元ソース破棄

# 3b. または少量なら逐次実行(通常価格、結果が即時)
python distill/distill.py run --sync --purge-raw
```

収集元は `distill/sources.txt` に「字幕の言語 | 本数 | URL または検索ワード」で1行ずつ書く。
日本語の動画からは、アプリの入力と同じ言葉づかいの語彙が取れる。取得済みの動画IDは
`distill/archive.txt`(IDのみ、内容は含まない)に記録され、同じ動画を二度蒸留しない。

目安コスト: 動画20本(≈30チャンク)で Opus 5.5 バッチなら $0.5〜1 程度(思考込み)、Sonnet 5.5 なら半額。`SURF_FEEL_MODEL=claude-sonnet-5-5` で抽出モデルを切り替えられる。

蒸留された語彙は次回の `surf-feel` 実行から自動的にマッチング対象になる。

## 開発

```bash
pip install -e ".[dev]"
pytest
```

テストはすべてオフライン(APIキー不要)で動く。

## 構成

```
src/surf_feel/
  axes.py        フィール6軸の定義
  models.py      FeelVector / VocabEntry / Proposal などのデータモデル
  translate.py   自由記述 → フィール軸ベクトル(Claude API / オフライン簡易版)
  dictionary.py  語彙辞書・ボードカタログのロード
  match.py       近傍検索+ボード特性の集計ランキング
  volume.py      浮力・寸法のガードレール計算
  propose.py     提案文の生成(Claude API / テンプレート)
  twist.py       一捻り: いまの板・フィンを読み取り、フィン変更案と次の一本を出す
  textutil.py    否定表現の判定・文字n-gram(オフライン翻訳と波質検出で共有)
  cli.py         CLIエントリポイント
  web.py         Webフォームサーバー(標準ライブラリのみ)+フィードバック保存
  public.py      公開版: GitHub へのフィードバック保存・アクセス制限
  evaluate.py    評価ハーネス・重みのチューニング(surf-feel-eval)
  learn.py       フィードバックからの学習(surf-feel-learn)
  static/        フォームのHTML
data/
  vocab_seed.json      シード語彙辞書
  vocab_distilled.json 蒸留パイプラインの出力(生成される)
  boards.json          ボードタイプカタログ(11種)
  examples.json        入力欄の下の例文ボタン(3言語)
  eval_cases.json      評価セット(dev / test)
  feedback/            Webフォームのフィードバック(feedback.jsonl)
  eval_cases_feedback.json  フィードバック由来の評価ケース(surf-feel-learn が生成)
  learned_boards.json  学習で補正したボードのフィール(採用時のみ生成)
distill/
  fetch_subtitles.py   YouTube字幕収集(yt-dlp)
  prompts.py           抽出プロンプト+JSONスキーマ
  distill.py           バッチ投入・回収・辞書マージ
```

## ロードマップ

- [x] **Phase 1**: 蒸留パイプライン(字幕収集→バッチ抽出→JSON語彙辞書)
- [x] **Phase 2**: 自由記述→フィール軸翻訳→辞書マッチング→提案生成の一気通貫CLI
- [ ] **Phase 3**: コーパス拡張(Stab、Surfer's Journal、Swaylock's)+ 語彙数増加時の embedding / Chroma 導入(蒸留の実走には `ANTHROPIC_API_KEY` が必要)
- [x] **Phase 4**: Webフォーム化(`surf-feel-web`)、第2候補・使い分け提案
- [x] **Phase 5**: 評価セット・自動チューニング・フィードバック学習の自己改善ループ、ボード11種・語彙90件に拡充
