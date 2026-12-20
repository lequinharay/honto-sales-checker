#!/usr/bin/env python3
"""
honto 電子書籍の一覧ページ（セール一覧など）を全ページ巡回して CSV を出力する。

出力列: ページ,書名,著者,ジャンル,現在の値段,元の値段,割引率,割引終了年月日,本の詳細URL

ジャンルは各作品の詳細ページのパンくず「2番目 / 3番目」（例: 漫画・コミック / 男性向けコミック）。
サブジャンルの無い本は2番目だけ（例: 暮らし・実用）。
詳細ページを1冊ずつ取得するため時間がかかる。不要なら --no-genre で省略できる。
ジャンル取得の進み具合（1冊ごとのログ）は -v/--verbose を付けたときだけ表示する。

取得を始める前に、リクエスト数・かかる時間・終了予定日時を見積もって表示し、
このまま実行するか / ジャンル無しで実行するか / 中止するかを確認する。
見積もりは最初の確認用リクエストの応答時間と --wait から計算する（見積もり用の追加リクエストはしない）。
確認を飛ばすには -y/--force を付ける（見積もりの表示は常に行う）。

使い方:
    pip install requests beautifulsoup4
    python3 hontoSalesChecker.py "https://honto.jp/ebook/search_0730_...html?relKw=cp10819222" -o sale.csv
    python3 hontoSalesChecker.py "https://honto.jp/cp/ebook/2026/historybooks" --sale-only
    python3 hontoSalesChecker.py "URL"            # CSVを標準出力
    python3 hontoSalesChecker.py "URL" -f table   # Markdownの表形式で標準出力
    python3 hontoSalesChecker.py "URL" --start-page 3 --end-page 5   # 3〜5ページ目だけ
    python3 hontoSalesChecker.py "URL" -v          # ジャンル取得のログも表示
    python3 hontoSalesChecker.py "URL" -y          # 見積もり後の確認を飛ばしてすぐ実行
    python3 hontoSalesChecker.py -h                # このヘルプを表示

受け付けるURL:
  - 一覧ページ (https://honto.jp/ebook/search_....html?...)
      → ページ内の表示件数の選択肢から最大（現状50件）に切り替えて取得。
        渡したURLの件数設定(10件/30件など)に関係なく、少ないリクエスト数で全件取れる。
        ページ番号(--start-page/--end-page)は最大件数で表示したときの番号。
  - 特集ページ (https://honto.jp/cp/...)
      → ページ内の relKw=cpXXXX を探し、その特集の全対象作品一覧を取得
"""
import argparse
import csv
import datetime as dt
import json
import math
import re
import sys
import time
import unicodedata
from urllib.parse import urljoin, urlparse, parse_qs, parse_qsl, urlencode

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en;q=0.8",
}
FIELDS = ["ページ", "書名", "著者", "ジャンル", "現在の値段", "元の値段", "割引率", "割引終了年月日", "本の詳細URL"]


FETCH_TIMES = []  # 各リクエストの応答時間(秒)。実行時間の見積もりに使う


def fetch(session, url):
    t0 = time.monotonic()
    r = session.get(url, headers=HEADERS, timeout=30)
    FETCH_TIMES.append(time.monotonic() - t0)
    r.raise_for_status()
    r.encoding = r.apparent_encoding if r.encoding is None else r.encoding
    return BeautifulSoup(r.text, "html.parser")


def to_list_url(session, url):
    """特集ページなら一覧URLに変換。一覧URLはページ番号(pgno)だけ外してそのまま返す。"""
    path = urlparse(url).path
    if "/ebook/search" in path:
        return with_page(url, 1)

    soup = fetch(session, url)
    for a in soup.select("a[href]"):
        q = parse_qs(urlparse(a["href"]).query)
        kw = q.get("relKw", [""])[0]
        if kw.startswith("cp"):
            return f"https://honto.jp/ebook/search_0750_09-salesnum7d.html?relKw={kw}"
    die(
        "このページから作品一覧へのリンク(relKw=cp...)が見つかりませんでした。\n"
        "特集ページの「一覧を見る」を開いた先のURL（/ebook/search_...）を渡してください。"
    )


def die(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def warn(msg):
    print(f"warning: {msg}", file=sys.stderr)


def with_page(url, page):
    """URLのページ番号(pgno)を page に。1ページ目は pgno を付けない。"""
    u = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "pgno"]
    if page > 1:
        q.insert(0, ("pgno", str(page)))
    return u._replace(query=urlencode(q)).geturl()


def per_page_options(soup, base_url):
    """表示件数の選択肢 [(件数, URL, 選択中か)]。"""
    opts = []
    for sel in soup.select("select"):
        for o in sel.select("option[value]"):
            m = re.fullmatch(r"(\d+)件", o.get_text(strip=True))
            if m:
                opts.append((int(m.group(1)), urljoin(base_url, o["value"]), o.has_attr("selected")))
        if opts:
            break
    return opts


def total_count(soup):
    """「検索結果 1,124件中 1件～50件を表示」の総件数。見つからなければ None。"""
    for el in soup.find_all(string=re.compile("件中")):
        m = re.search(r"([\d,]+)\s*件中", el.parent.get_text("", strip=True))
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def last_page_of(soup, per_page):
    total = total_count(soup)
    if total is not None and per_page:
        return math.ceil(total / per_page)
    # 総件数が取れないときはページャの最大の番号
    nums = [int(t) for li in soup.select("ul.stPager li")
            if (t := li.get_text(strip=True)).isdigit()]
    return max(nums, default=1)


def yen(text):
    m = re.search(r"([\d,]+)\s*円?", text or "")
    return int(m.group(1).replace(",", "")) if m else None


def discount(text, price, old):
    """'92%OFF' 表記を優先し、無ければ値段から計算した割引率(%)。"""
    m = re.search(r"(\d+)\s*%\s*OFF", text or "", re.I)
    if m:
        return int(m.group(1))
    if price is not None and old:
        return round((old - price) * 100 / old)
    return None


def end_date(text, today):
    """'12/31まで' や '2027/1/5まで' を YYYY-MM-DD に。年が無い場合は今日以降で最も近い日付と解釈。"""
    m = re.search(r"(?:(\d{4})/)?(\d{1,2})/(\d{1,2})\s*まで", text or "")
    if not m:
        return ""
    y, mo, d = m.groups()
    mo, d = int(mo), int(d)
    if y:
        year = int(y)
    else:
        year = today.year + (1 if (mo, d) < (today.month, today.day) else 0)
    return f"{year:04d}-{mo:02d}-{d:02d}"


def parse_items(soup, base_url, today):
    rows = []
    for info in soup.select("div.stInfo"):
        title_a = info.select_one("a.dyTitle")
        if not title_a:
            continue
        price_el = info.select_one(".dyPrice")
        # <span class="stOldPrice">通常<span class="stOldPrice">1,320円</span></span>
        old_el = info.select_one("span.stOldPrice")
        end_el = info.select_one(".stIconProduct01")
        end_text = end_el.get_text(" ", strip=True) if end_el else ""
        if "まで" not in end_text:  # 念のため項目全体からも探す
            end_text = " ".join(
                s.get_text(" ", strip=True) for s in info.select(".stData li")
                if "まで" in s.get_text()
            )
        price = yen(price_el.get_text()) if price_el else None
        old = yen(old_el.get_text()) if old_el else None
        off_el = info.select_one(".dyPriceCampaign")
        authors = [a.get_text(strip=True) for a in info.select(".dyAuthor a.dyAuthorLink")]
        if not authors:
            au_el = info.select_one(".dyAuthor")
            authors = [au_el.get_text(" ", strip=True)] if au_el else []
        rows.append({
            "書名": title_a.get_text(strip=True),
            "著者": " / ".join(authors),
            "ジャンル": "",
            "現在の値段": price,
            "元の値段": old,
            "割引率": discount(off_el.get_text() if off_el else "", price, old),
            "割引終了年月日": end_date(end_text, today),
            "本の詳細URL": urljoin(base_url, title_a["href"]),
        })
    return rows


GENRE_LINK = re.compile(r"/ebook/(?:gr/|search_02)")


def genre(session, url):
    """詳細ページのパンくず(JSON-LD BreadcrumbList)の「2番目 / 3番目」（大分類 / サブジャンル）。
    サブジャンルが無くパンくず3番目が出版社などになる本は、2番目（大分類）だけを返す。"""
    try:
        soup = fetch(session, url)
    except requests.RequestException as e:
        warn(f"ジャンル取得失敗: {url} ({e})")
        return ""
    crumbs = []  # (リンクURL, 名前) をパンくず順に
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(sc.string or "")
        except ValueError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict) and d.get("@type") == "BreadcrumbList":
                items = sorted(d.get("itemListElement", []), key=lambda e: e.get("position", 0))
                crumbs = [((e.get("item") or {}).get("@id", ""),
                           (e.get("item") or {}).get("name", "") or e.get("name", ""))
                          for e in items]
    genres = [name for link, name in crumbs if GENRE_LINK.search(link)]
    return " / ".join(genres[:2])


def disp_width(s):
    """端末での表示幅。全角(W/F)=2、結合文字・ゼロ幅=0、その他(曖昧幅含む)=1。"""
    w = 0
    for c in s:
        if unicodedata.combining(c) or unicodedata.category(c) in ("Mn", "Me", "Cf"):
            continue
        w += 2 if unicodedata.east_asian_width(c) in "WF" else 1
    return w


def pad(s, width, right=False):
    space = " " * (width - disp_width(s))
    return space + s if right else s + space


def write_table(out, rows, fields=FIELDS):
    """列幅をそろえた Markdown の表。値段・割引率は右寄せ。"""
    def cell(r, k):
        v = r[k]
        if v is None or v == "":
            return "-"
        if k == "割引率":
            return f"{v}%"
        s = f"{v:,}" if isinstance(v, int) else str(v)
        return s.replace("|", "\\|").replace("\n", " ")

    right_cols = {"現在の値段", "元の値段", "割引率"}
    table = [[cell(r, k) for k in fields] for r in rows]
    # 区切り行に最低3文字(---:)必要
    widths = [max([3, disp_width(h)] + [disp_width(row[i]) for row in table])
              for i, h in enumerate(fields)]

    def line(cells):
        return "| " + " | ".join(
            pad(v, widths[i], fields[i] in right_cols) for i, v in enumerate(cells)) + " |"

    print(line(fields), file=out)
    print("|" + "|".join(
        ("-" * (w + 1) + ":") if fields[i] in right_cols else ("-" * (w + 2))
        for i, w in enumerate(widths)) + "|", file=out)
    for row in table:
        print(line(row), file=out)


def fmt_duration(sec):
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}時間{m:02d}分{s:02d}秒"
    if m:
        return f"{m}分{s:02d}秒"
    return f"{s}秒"


def eta_line(n_requests, per_request):
    sec = n_requests * per_request
    finish = dt.datetime.now() + dt.timedelta(seconds=sec)
    return f"約{fmt_duration(sec)}（終了予定 {finish:%Y-%m-%d %H:%M} ごろ）"


def show_estimate(list_reqs, n_items, per_request, args):
    """見積もりを表示し、ジャンル込み/無しそれぞれの (リクエスト数) を返す。"""
    genre_reqs = n_items
    upper = "最大" if args.sale_only else ""
    print("", file=sys.stderr)
    print("==== 実行時間の見積もり ====", file=sys.stderr)
    print(f"  一覧ページ: 残り{list_reqs}回 / 対象作品: {upper}約{n_items}件", file=sys.stderr)
    print(f"  1リクエストあたり 約{per_request:.1f}秒（待ち{args.wait:g}秒 + 応答"
          f"{per_request - args.wait:.1f}秒）", file=sys.stderr)
    if args.no_genre:
        print(f"  ジャンル無し: {list_reqs}回 → {eta_line(list_reqs, per_request)}", file=sys.stderr)
    else:
        total = list_reqs + genre_reqs
        print(f"  ジャンル込み: {upper}{total}回 → {eta_line(total, per_request)}", file=sys.stderr)
        print(f"  ジャンル無し(--no-genre): {list_reqs}回 → {eta_line(list_reqs, per_request)}",
              file=sys.stderr)
    if args.sale_only and not args.no_genre:
        print("  ※ --sale-only のジャンル取得は値引き中の作品だけなので、実際はこれより短い",
              file=sys.stderr)
    print("============================", file=sys.stderr)


def confirm(args):
    """このまま実行するかを対話で確認。ジャンル無しを選んだら args.no_genre を立てる。"""
    if args.force:
        return
    if not sys.stdin.isatty():
        die("実行してよいかを確認できません（標準入力が端末ではない）。確認なしで実行するには -y/--force を付けてください")
    choices = {"y": "このまま実行", "n": "中止"}
    if not args.no_genre:
        choices = {"y": "このまま実行", "g": "ジャンル無しで実行", "n": "中止"}
    prompt = "どうしますか？ " + " / ".join(f"{k}: {v}" for k, v in choices.items()) + " [y]: "
    while True:
        print(prompt, end="", file=sys.stderr, flush=True)
        try:
            ans = input().strip().lower() or "y"
        except (EOFError, KeyboardInterrupt):
            print("", file=sys.stderr)
            ans = "n"
        if ans in choices:
            break
    if ans == "n":
        print("中止しました", file=sys.stderr)
        sys.exit(1)
    if ans == "g":
        args.no_genre = True


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.strip(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("url", help="一覧ページ(/ebook/search_...)または特集ページ(/cp/...)のURL")
    ap.add_argument("-o", "--output", help="出力CSVファイル（省略時は標準出力）")
    ap.add_argument("-f", "--format", choices=["csv", "table"], default="csv",
                    help="出力形式: csv(既定) / table(列をそろえたMarkdownの表)")
    ap.add_argument("--no-genre", action="store_true",
                    help="ジャンルを取得しない（詳細ページを巡回しないので速い）")
    ap.add_argument("--sale-only", action="store_true", help="値引きされている作品だけ出力")
    ap.add_argument("--wait", type=float, default=1.0, help="ページ取得の間隔(秒) 既定1.0")
    ap.add_argument("-s", "--start-page", type=int, default=1,
                    help="取得を始めるページ番号（表示件数を最大にしたときの番号） 既定1")
    ap.add_argument("-e", "--end-page", type=int,
                    help="取得を終えるページ番号（このページも含む） 既定は最終ページ")
    ap.add_argument("-y", "--force", action="store_true",
                    help="見積もり後の「実行しますか？」の確認を飛ばす（見積もりは表示する）")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="ジャンル取得のログ（1冊ごと）も表示する")
    args = ap.parse_args()

    today = dt.date.today()
    session = requests.Session()
    if args.start_page < 1:
        die(f"--start-page は1以上を指定してください（指定値: {args.start_page}）")
    if args.end_page is not None and args.end_page < args.start_page:
        die(f"--end-page({args.end_page}) が --start-page({args.start_page}) より小さくなっています")

    url = to_list_url(session, args.url)

    # 1回目: 渡されたURLの1ページ目で、表示件数の選択肢と総件数を調べる
    print(f"[確認] {url}", file=sys.stderr)
    soup = fetch(session, url)
    soup_page = 1  # soup が何ページ目か
    opts = per_page_options(soup, url)
    if opts:
        best = max(opts, key=lambda o: o[0])
        cur = next((o for o in opts if o[2]), None)
        per_page = best[0]
        if cur is None or cur[0] != best[0]:
            print(f"表示件数を{cur[0] if cur else '?'}件 → {best[0]}件に変更", file=sys.stderr)
            url = with_page(best[1], 1)
            # 開始ページを直接取りに行く（総件数はどのページにも載っている）
            time.sleep(args.wait)
            print(f"[{args.start_page}] {with_page(url, args.start_page)}", file=sys.stderr)
            soup = fetch(session, with_page(url, args.start_page))
            soup_page = args.start_page
            if args.start_page > 1 and total_count(soup) is None:
                # 存在しないページだと総件数が載らないので、1ページ目で数え直す
                time.sleep(args.wait)
                print(f"[確認] {url}", file=sys.stderr)
                soup = fetch(session, url)
                soup_page = 1
    else:
        warn("表示件数の選択肢が見つからないため、渡されたURLの件数設定のまま取得します")
        per_page = len(soup.select("div.stInfo a.dyTitle")) or None

    if total_count(soup) == 0:
        die("この一覧には作品が1件もありません")
    last = last_page_of(soup, per_page)
    if args.start_page > last:
        die(f"開始ページ {args.start_page} は存在しません（{per_page}件表示で最終ページは {last}）")
    end = last
    if args.end_page is not None:
        if args.end_page > last:
            warn(f"終了ページ {args.end_page} は存在しません（{per_page}件表示で最終ページは {last}）。"
                 f"最終ページ {last} まで取得します")
        else:
            end = args.end_page
    print(f"{args.start_page}〜{end}ページ / 全{last}ページ（{per_page}件表示）が対象です",
          file=sys.stderr)

    # 見積もり（ここまでのリクエストの応答時間から。追加のリクエストはしない）
    pages = end - args.start_page + 1
    list_reqs = pages - (1 if args.start_page <= soup_page <= end else 0)
    total = total_count(soup)
    if per_page:
        upto = end * per_page if total is None else min(total, end * per_page)
        n_items = max(0, upto - (args.start_page - 1) * per_page)
    else:
        n_items = len(soup.select("div.stInfo a.dyTitle")) * pages
    per_request = args.wait + sum(FETCH_TIMES) / len(FETCH_TIMES)
    show_estimate(list_reqs, n_items, per_request, args)
    confirm(args)
    n_reqs = list_reqs + (0 if args.no_genre else n_items)
    print(f"開始します: {eta_line(n_reqs, per_request)}", file=sys.stderr)
    started = time.monotonic()

    rows, seen = [], set()
    for page in range(args.start_page, end + 1):
        page_url = with_page(url, page)
        if page != soup_page:
            time.sleep(args.wait)
            print(f"[{page}] {page_url}", file=sys.stderr)
            soup = fetch(session, page_url)
        for r in parse_items(soup, page_url, today):
            r["ページ"] = page
            if r["本の詳細URL"] in seen:
                continue
            seen.add(r["本の詳細URL"])
            rows.append(r)
    # ページ番号は出力中の最大値の桁数で0埋め（例: 最大23 → 01, 02, ..., 23）
    digits = len(str(max((r["ページ"] for r in rows), default=1)))
    for r in rows:
        r["ページ"] = f"{r['ページ']:0{digits}d}"

    if args.sale_only:
        rows = [r for r in rows if r["元の値段"] is not None]

    if not args.no_genre:
        for i, r in enumerate(rows, 1):
            if args.verbose:
                print(f"[ジャンル {i}/{len(rows)}] {r['本の詳細URL']}", file=sys.stderr)
            time.sleep(args.wait)
            r["ジャンル"] = genre(session, r["本の詳細URL"])

    fields = [f for f in FIELDS if not (args.no_genre and f == "ジャンル")]
    enc = "utf-8-sig" if (args.output and args.format == "csv") else "utf-8"
    out = open(args.output, "w", newline="", encoding=enc) if args.output else sys.stdout
    try:
        if args.format == "table":
            write_table(out, rows, fields)
        else:
            w = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({k: ("" if v is None else (f"{v}%" if k == "割引率" else v))
                            for k, v in r.items()})
    finally:
        if args.output:
            out.close()
    print(f"{len(rows)}件 / {pages}ページ（所要 {fmt_duration(time.monotonic() - started)}）",
          file=sys.stderr)


if __name__ == "__main__":
    main()
