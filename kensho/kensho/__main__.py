"""使い方:
  python -m kensho collect                 # 懸賞を収集して DB に保存
  python -m kensho list [--all]            # 当たりやすさ順に表示
  python -m kensho apply                   # Webフォームに自動入力（ドライラン、送信しない）
  python -m kensho apply --submit          # 実際に送信
  python -m kensho apply --url URL --headed  # 1件だけ画面を見ながら
  python -m kensho mark URL won|lost|applied|skipped
  python -m kensho report                  # data/report.html を生成
  python -m kensho daily [--submit]        # collect → apply → report
"""
import argparse
import sys
from pathlib import Path

import yaml

from . import collect, db, report

ROOT = Path(__file__).resolve().parent.parent


def load(name: str, required=True) -> dict:
    p = ROOT / "config" / name
    if not p.exists():
        if required:
            sys.exit(f"{p} がありません。profile.example.yaml をコピーして作成してください。")
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kensho", description="懸賞キャンペーン収集・応募ツール")
    ap.add_argument("--db", default=str(ROOT / "data" / "kensho.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect"); c.add_argument("--limit", type=int)
    l = sub.add_parser("list"); l.add_argument("--all", action="store_true"); l.add_argument("-n", type=int, default=40)
    for name in ("apply", "daily"):
        a = sub.add_parser(name)
        a.add_argument("--submit", action="store_true", help="実際に送信する（指定しなければドライラン）")
        a.add_argument("--headed", action="store_true", help="ブラウザ画面を表示")
        a.add_argument("--limit", type=int)
        if name == "apply":
            a.add_argument("--url")
    m = sub.add_parser("mark"); m.add_argument("url"); m.add_argument("status", choices=["won", "lost", "applied", "skipped", "new", "manual"]); m.add_argument("--note")
    sub.add_parser("report")
    args = ap.parse_args(argv)

    con = db.connect(args.db)
    sources = load("sources.yaml")

    if args.cmd in ("collect", "daily"):
        n = collect.run(con, sources, getattr(args, "limit", None) if args.cmd == "collect" else None)
        print(f"新規 {n} 件")
    if args.cmd in ("apply", "daily"):
        from . import apply
        apply.run(con, load("profile.yaml"), submit=args.submit, headed=args.headed,
                  limit=args.limit, url=getattr(args, "url", None), data_dir=str(ROOT / "data"))
    if args.cmd == "list":
        q = "SELECT * FROM campaigns" + ("" if args.all else
             " WHERE status IN ('new','manual') AND (deadline IS NULL OR deadline >= date('now','localtime'))")
        for r in con.execute(q + " ORDER BY score DESC LIMIT ?", (args.n,)):
            print(f"{r['score'] or 0:>4.0f} [{r['entry_type']:<8}] {r['status']:<8} 締切:{r['deadline'] or '----------'} "
                  f"当選:{r['winners'] or '-':>5}  {(r['title'] or '')[:40]}\n      {r['url']}")
    if args.cmd == "mark":
        db.set_status(con, args.url, args.status, args.note)
        print("更新しました")
    if args.cmd in ("report", "daily"):
        print(f"レポート: {report.build(con, sources, ROOT / 'data' / 'report.html')}")
    if args.cmd == "list" or args.cmd == "mark":
        won = con.execute("SELECT COUNT(*) FROM campaigns WHERE status='won'").fetchone()[0]
        applied = con.execute("SELECT COUNT(*) FROM campaigns WHERE status IN ('applied','won','lost')").fetchone()[0]
        print(f"\n応募 {applied} 件 / 当選 {won} 件")


if __name__ == "__main__":
    main()
