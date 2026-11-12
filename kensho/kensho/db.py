import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    url          TEXT PRIMARY KEY,
    title        TEXT,
    source       TEXT,
    prize        TEXT,
    winners      INTEGER,
    deadline     TEXT,      -- YYYY-MM-DD
    entry_type   TEXT,      -- web / x / line / hagaki / closed / instagram / unknown
    form_url     TEXT,
    prohibited   INTEGER DEFAULT 0,  -- 自動応募禁止の記載あり
    score        REAL,
    first_seen   TEXT DEFAULT (datetime('now','localtime')),
    status       TEXT DEFAULT 'new', -- new / applied / skipped / failed / manual / won / lost
    note         TEXT,
    applied_at   TEXT
);
"""


def connect(path: str | Path = "data/kensho.db") -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def upsert(con, c: dict) -> bool:
    """新規なら True。既存は status を保ったまま情報だけ更新。"""
    exists = con.execute("SELECT 1 FROM campaigns WHERE url=?", (c["url"],)).fetchone()
    cols = ["title", "source", "prize", "winners", "deadline", "entry_type", "form_url", "prohibited", "score"]
    if exists:
        sets = ", ".join(f"{k}=COALESCE(?, {k})" for k in cols)
        con.execute(f"UPDATE campaigns SET {sets} WHERE url=?", [c.get(k) for k in cols] + [c["url"]])
    else:
        con.execute(
            f"INSERT INTO campaigns (url, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
            [c["url"]] + [c.get(k) for k in cols],
        )
    con.commit()
    return not exists


def set_status(con, url: str, status: str, note: str | None = None):
    applied = status == "applied"
    con.execute(
        "UPDATE campaigns SET status=?, note=COALESCE(?, note),"
        " applied_at=CASE WHEN ? THEN datetime('now','localtime') ELSE applied_at END WHERE url=?",
        (status, note, applied, url),
    )
    con.commit()
