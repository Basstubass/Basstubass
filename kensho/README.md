# kensho — 懸賞キャンペーン収集・自動応募ツール

Web から抽選キャンペーンを集め、**当たりやすい順**に並べ、Web フォーム懸賞には
**自動入力・自動送信**まで行います。応募・当選の記録も管理します。自分の PC で動かします。

```
collect（収集）→ score（当たりやすさ採点）→ apply（自動応募）→ report / mark（記録）
```

## セットアップ

```bash
cd kensho
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cp config/profile.example.yaml config/profile.yaml   # 氏名・住所などを記入（git管理外）
```

## 使い方

```bash
python -m kensho collect              # 収集して data/kensho.db に保存
python -m kensho list                 # 当たりやすさ順に表示
python -m kensho apply --headed       # まずは画面を見ながらドライラン（入力だけ・送信しない）
python -m kensho apply --submit       # 本番：自動送信
python -m kensho report               # data/report.html（一覧・X検索リンク付き）
python -m kensho mark <URL> won       # 当選を記録（lost / skipped なども可）
python -m kensho daily --submit       # collect → apply → report を一括
```

毎日自動で回したい場合は、Windows の「タスク スケジューラ」や macOS/Linux の cron に
`python -m kensho daily --submit` を登録してください。

ドライラン時は `data/screenshots/` に入力後の画面が保存されます。**最初は必ずドライランで
入力内容が正しいか確認してから `--submit` を使ってください。**

## 当たりやすさスコア（`kensho/score.py`）

| 要素 | 加点の考え方 |
|---|---|
| 応募方法 | クローズド > ハガキ > Webフォーム > LINE > X（手間が多いほど倍率が低い） |
| 当選数 | 多いほど加点（1000名以上で最大） |
| 締切 | 7日以内は加点（取りこぼし防止）、締切済みは除外 |
| 自動応募禁止の記載 | 大幅減点・自動応募の対象外 |

## 自動応募の範囲と安全策

| 種類 | 扱い |
|---|---|
| Web フォーム（CAPTCHA・ログインなし） | 自動入力 → 確認画面 → 送信 → 完了画面を確認して `applied` |
| CAPTCHA / ログイン必須 | 突破せず `manual` にしてレポートに表示（手動で応募） |
| 規約に「自動応募禁止」 | `skipped`（当選無効を避けるため） |
| X / LINE / Instagram | **自動操作しない**。レポートにリンクと X 検索リンクを出すので手動で応募 |

- X 等の SNS は自動のフォロー・リポストを規約で禁止しており、アカウント凍結の対象になるため対象外にしています。
- 同じキャンペーンへの重複応募はしません（DB で管理）。1日の上限・送信間隔は `profile.yaml` の `apply:` で調整。
- 収集はホストごとに間隔を空けて取得します。各サイトの利用規約・robots.txt を守ってください。

## 収集元の追加・調整（`config/sources.yaml`）

- `rss`: RSS/Atom（安定）。懸賞まとめブログの多くが提供しています。
- `html`: 一覧ページ。キーワードを含むリンクを自動抽出。精度を上げたいときは `link_selector`（CSS）を指定。
- `urls`: 気になるキャンペーン URL を直接登録。

サイト構成は変わるため、`collect` で「0 件」と出たソースは URL やセレクタを見直してください。

## テスト

```bash
pip install pytest && python -m pytest -q
```
