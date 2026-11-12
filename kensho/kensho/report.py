"""一覧レポート（HTML）を生成。ブラウザで開いて手動応募・状況確認に使う。"""
import html
from datetime import date
from pathlib import Path
from urllib.parse import quote

TYPE_LABEL = {"web": "Webフォーム", "x": "X", "line": "LINE", "instagram": "Instagram",
              "hagaki": "ハガキ", "closed": "クローズド", "unknown": "不明"}


def build(con, sources_cfg: dict, out="data/report.html") -> Path:
    rows = con.execute(
        """SELECT * FROM campaigns WHERE (deadline IS NULL OR deadline >= date('now','localtime'))
           AND status NOT IN ('lost') ORDER BY status='new' DESC, score DESC"""
    ).fetchall()
    stats = dict(con.execute("SELECT status, COUNT(*) FROM campaigns GROUP BY status").fetchall())
    e = html.escape
    trs = []
    for r in rows:
        days = (date.fromisoformat(r["deadline"]) - date.today()).days if r["deadline"] else None
        form = f"<a href='{e(r['form_url'])}' target='_blank'>フォーム</a>" if r["form_url"] else ""
        trs.append(
            f"<tr class='s-{r['status']}'><td>{r['score'] or 0:.0f}</td>"
            f"<td><a href='{e(r['url'])}' target='_blank'>{e(r['title'] or r['url'])}</a>"
            f"<div class='sub'>{e(r['prize'] or '')}</div></td>"
            f"<td>{TYPE_LABEL.get(r['entry_type'], r['entry_type'])}</td>"
            f"<td>{r['winners'] or ''}</td>"
            f"<td>{e(r['deadline'] or '')}{f' (あと{days}日)' if days is not None else ''}</td>"
            f"<td>{e(r['status'])}<div class='sub'>{e(r['note'] or '')}</div></td>"
            f"<td>{form}</td></tr>"
        )
    xs = "".join(
        f"<li><a target='_blank' href='https://x.com/search?q={quote(q)}&f=live'>{e(q)}</a></li>"
        for q in sources_cfg.get("x_searches", [])
    )
    doc = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>懸賞リスト</title>
<style>
body{{font-family:system-ui,sans-serif;margin:16px;background:#fafafa;color:#222}}
table{{border-collapse:collapse;width:100%;background:#fff}} th,td{{border-bottom:1px solid #ddd;padding:6px;vertical-align:top;font-size:14px}}
th{{background:#333;color:#fff;position:sticky;top:0}} .sub{{color:#777;font-size:12px}}
.s-applied{{background:#eef7ee}} .s-won{{background:#fff4c2}} .s-manual{{background:#eef3ff}} .s-failed,.s-skipped{{color:#999}}
</style>
<h1>懸賞リスト <small>{date.today()}</small></h1>
<p>{' / '.join(f'{k}: {v}' for k, v in stats.items())}</p>
<h2>X の新着キャンペーン検索（手動で応募）</h2><ul>{xs}</ul>
<table><tr><th>スコア</th><th>キャンペーン</th><th>応募方法</th><th>当選数</th><th>締切</th><th>状態</th><th></th></tr>
{''.join(trs)}</table></html>"""
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc, encoding="utf-8")
    return p
