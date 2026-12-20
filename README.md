# Honto Sales Checker

honto の電子書籍一覧ページ（セール一覧など）を全ページ取得し、CSV または Markdown の表で一覧にするスクリプト。

サイト上では1ページ最大50件ずつしか見られないが、このスクリプトなら全ページ分をまとめて出力できる。

## セットアップ

Python 3.8 以上が必要（動作確認は 3.15）。

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

スクリプトには実行権限が付いているので、venv を有効にしていれば `./hontoSalesChecker.py "URL"` でも実行できる。

## 使い方

```sh
python3 hontoSalesChecker.py "URL"                              # CSVを標準出力
python3 hontoSalesChecker.py "URL" -o sale.csv                  # CSVファイルに保存（Excel向けにBOM付きUTF-8）
python3 hontoSalesChecker.py "URL" -f table                     # Markdownの表で標準出力
python3 hontoSalesChecker.py "URL" --sale-only                  # 値引き中の作品だけ
python3 hontoSalesChecker.py "URL" --start-page 3 --end-page 5  # 3〜5ページ目だけ
python3 hontoSalesChecker.py "URL" --no-genre                   # ジャンルを取らない（速い）
python3 hontoSalesChecker.py "URL" -v                           # ジャンル取得のログも表示
python3 hontoSalesChecker.py -h                                 # ヘルプ
```

### 受け付けるURL

| 種類 | 例 | 動き |
| --- | --- | --- |
| 一覧ページ | `https://honto.jp/ebook/search_0730_...html?relKw=cp10819222` | 表示件数を最大（現状50件）に切り替えて取得 |
| 特集ページ | `https://honto.jp/cp/ebook/2026/historybooks` | ページ内の `relKw=cpXXXX` を探し、その特集の対象作品一覧を取得 |

渡したURLの表示件数（10件/30件など）や `pgno=` の指定に関係なく、ページ内の件数の選択肢から最大の件数に切り替えて、1ページ目から取得する。
1ページあたりの件数を最大にすることで、リクエストの回数を減らしている。

## オプション

| オプション | 説明 |
| --- | --- |
| `-o, --output FILE` | 出力ファイル。省略時は標準出力 |
| `-f, --format {csv,table}` | `csv`（既定）または `table`（列をそろえた Markdown の表） |
| `-s, --start-page N` | 取得を始めるページ番号（既定 1） |
| `-e, --end-page N` | 取得を終えるページ番号。このページも含む（既定は最終ページ） |
| `--sale-only` | 値引きされている作品だけ出力 |
| `--no-genre` | ジャンルを取得しない（詳細ページを巡回しないので速い）。ジャンル列も出力しない |
| `--wait SEC` | リクエストの間隔（秒）。既定 1.0 |
| `-v, --verbose` | ジャンル取得のログ（1冊ごと）も表示 |
| `-h, --help` | ヘルプを表示 |

### ページ範囲の指定

- ページ番号は、表示件数を最大（50件）にしたときの番号。
- 終了ページが最終ページより大きいと、取得前に warning を出し、最終ページまで取得する。
- 開始ページが最終ページより大きいと、error を出して終了する（終了コード 1）。
- 終了ページが開始ページより小さい場合や、開始ページが 1 未満の場合も error で終了する。

## 出力項目

| 列 | 内容 |
| --- | --- |
| ページ | その作品が載っていた一覧のページ番号。出力中の最大のページ番号に桁数を合わせて0埋め（例: 最大23 → `01`〜`23`） |
| 書名 | |
| 著者 | 複数いる場合は ` / ` 区切り |
| ジャンル | 詳細ページのパンくずの「2番目 / 3番目」（例: `漫画・コミック / 男性向けコミック`）。サブジャンルが無い本は2番目だけ（例: `暮らし・実用`） |
| 現在の値段 | 円 |
| 元の値段 | 値引き前の値段。値引きが無ければ空 |
| 割引率 | `92%` の形。一覧の「○%OFF」表記を使い、無ければ値段から計算 |
| 割引終了年月日 | `YYYY-MM-DD`。年の書かれていない日付は、今日以降でいちばん近い日付と見なす |
| 本の詳細URL | |

`-f table` の場合は Markdown の表として出力し、全角文字の幅も考えて列をそろえる。
値段と割引率は右寄せで、値段は3桁ごとにカンマで区切る。値が無いところは `-` を出す。

## 注意

- ジャンルは作品ごとに詳細ページを開いて取るため、`冊数 × --wait` 秒ほど余計に時間がかかる。不要なら `--no-genre` を使う。
- honto のページ構造が変わると取得できなくなることがある。
- honto のサーバーに自動でアクセスするスクリプトなので、個人的な利用の範囲で使い、`--wait` を短くしすぎないこと。

## ライセンス

[MIT](LICENSE)
