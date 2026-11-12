"""当たりやすさスコア（高いほど優先）。経験則ベースの単純な加点方式。"""
from datetime import date

TYPE_BONUS = {
    "closed": 30,     # 購入が必要 → 応募者が少ない
    "hagaki": 25,     # 手間がかかる → 倍率低め
    "web": 15,        # フォーム入力が必要 → X より倍率低め
    "line": 5,
    "instagram": 3,
    "x": 0,           # 応募が簡単 → 倍率が非常に高い
    "unknown": 5,
}


def score(c: dict, today: date | None = None) -> float:
    today = today or date.today()
    s = TYPE_BONUS.get(c.get("entry_type") or "unknown", 5)
    w = c.get("winners") or 0
    if w >= 1000:
        s += 30
    elif w >= 100:
        s += 22
    elif w >= 30:
        s += 15
    elif w >= 10:
        s += 8
    elif w >= 1:
        s += 2
    if c.get("deadline"):
        days = (date.fromisoformat(c["deadline"]) - today).days
        if days < 0:
            return -100  # 締切済み
        if days <= 7:
            s += 5    # 応募しそびれ防止
        elif days > 60:
            s -= 3
    if c.get("form_url"):
        s += 5
    if c.get("prohibited"):
        s -= 20
    return float(s)
