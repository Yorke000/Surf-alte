# Threads の自動投稿

queue.json に積んだ文面を、GitHub Actions が 1日3回・1本ずつ出す。
出したら queue から消えて `log.jsonl` に残る。公開リポジトリなら Actions は無料なので、費用は ¥0
（非公開にすると分数課金になる）。

```
queue.json ──(08:17 / 12:23 / 21:37 JST)──▶ Threads API ──▶ log.jsonl
     ▲                                                        │
     └──────── 1本出すたびに queue と log をコミットして戻す ◀──┘
```

## 準備（最初の1回だけ）

1. **Meta の開発者アプリ**を作る（アプリ種別で Threads のユースケースを選ぶ）。自分のアカウントに出すだけなら App Review は不要。
2. ユースケースで `threads_content_publish` を追加し、「アプリの役割」で投稿先を **Threadsテスター** に招待する。
   招待は Threads の 設定 → ウェブサイトのアクセス許可 → 招待 で承認する。
3. **長期トークン**（60日）を取る。ユースケースの「設定」にある「ユーザートークン生成ツール」で発行する。
4. リポジトリの **Settings → Secrets and variables → Actions** に `THREADS_ACCESS_TOKEN` を入れる。
   `THREADS_USER_ID` は省略できる（トークンから調べる）。
5. （任意・トークンの自動更新まで無人にする場合）`GH_PAT` を入れる。中身は `secrets` を編集できる
   Personal Access Token。無い場合、トークン更新は手で行う（月1回、アプリ画面で発行し直して Secrets を差し替える）。

## 運用

```bash
python3 tools/threads/post.py --list          # 投稿待ちを見る（API を叩かない）
python3 tools/threads/post.py --dry-run       # 検査とプレビューだけ
python3 tools/threads/post.py --add "文面" --topic サーフィン   # 投稿待ちに1本足す
python3 tools/threads/post.py --check         # 残りの投稿枠を見る（要トークン）
```

- 足したら **commit & push**。次の定期実行が先頭の1本を出す。
- 手で試すときは Actions → `threads-post` → Run workflow。`dry_run` のチェックは**外すと本当に投稿される**。
- 同じ文面は2回出さない。出す前に自分の最近の投稿50件を読み、同じ文面があれば出さずに queue から外す。
  読めないときは出さない。公開の応答が切れたら `container_id` を queue に残し、次の回はそこから続ける。
- 失敗すると `log.jsonl` に `status: "error"` で理由が残り、queue の文面は消えない（次の実行で再挑戦）。

## API の決まり（2026年12月時点）

| 項目 | 値 |
|---|---|
| 本文 | 500文字まで（絵文字は UTF-8 のバイト数で数える） |
| リンク | 1投稿に5本まで |
| トピック | 1投稿に1つ、1〜50文字。「.」と「&」は不可（`topic_tag`） |
| 権限 | `threads_basic`（最近の投稿の確認に必要）と `threads_content_publish` |
| 投稿数 | プロフィールあたり 250投稿 / 24時間（移動窓） |
| コンテナ | 作ってから24時間で失効。公開は2段階（作る→公開） |
| トークン | 長期トークンは60日。更新は `threads-token` が月1回 |
| 2027-03-22 以降 | API を使えるのは「公開」かつ18歳以上のプロフィールだけ（予定） |

## 気をつけること

- **このリポジトリは公開**。queue の文面は投稿前から誰でも読める。出す直前まで置かないほうがよい文面は、ここに積まない。
- GitHub の定期実行は数分遅れることがあり、混んでいると飛ぶ。時刻に厳密な用途には向かない（`keepalive.yml` の実測メモ参照）。
- 60日リポジトリに動きがないと、定期実行は自動で止まる。
- 返信（reply）や引用はこの仕組みの外。必要になったら別途。
