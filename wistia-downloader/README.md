# Wistia Video Downloader(Chrome 拡張機能)

開いているページに埋め込まれた Wistia 動画を検出し、画質を選んでダウンロードする Chrome 拡張機能(Manifest V3)です。

## 機能

- ページ内(iframe 含む)の Wistia 動画を自動検出
  - `wistia_async_XXXXXXXXXX` 形式の埋め込み
  - `fast.wistia.net/embed/iframe/…` の iframe
  - `<wistia-player media-id="…">`
  - `window.Wistia` JS API
- 動画タイトル・サムネイル・再生時間を表示
- 画質(Original / 1080p / 720p …)を選んで MP4 でダウンロード
- Wistia の URL またはメディア ID(10 文字)を手動入力して追加

## インストール

1. このフォルダ(`wistia-downloader/`)をローカルに置く
2. Chrome で `chrome://extensions` を開く
3. 右上の「デベロッパー モード」をオンにする
4. 「パッケージ化されていない拡張機能を読み込む」でこのフォルダを選択

## 使い方

1. Wistia 動画のあるページを開く
2. ツールバーの拡張機能アイコンをクリック
3. 画質を選んで「ダウンロード」

見つからない場合は、動画を一度再生してから ⟳ で再スキャンするか、URL / ID を入力してください。

## 仕組み

メディア ID ごとに `https://fast.wistia.com/embed/medias/{id}.json` を取得し、`assets` に含まれる動画ファイルの URL を `chrome.downloads` でダウンロードします。パスワード保護・非公開の動画は取得できません。

## 注意

ダウンロードは権利者の許可がある動画、または利用規約で認められている範囲でのみ行ってください。
