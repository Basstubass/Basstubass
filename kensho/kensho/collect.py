"""ソース（RSS / 一覧ページ / URL直指定）からキャンペーン候補を集め、詳細を解析して DB に保存。"""
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import db, extract, score


class Fetcher:
    def __init__(self, cfg: dict):
        self.interval = cfg.get("min_interval_sec", 3)
        self.timeout = cfg.get("timeout_sec", 20)
        self.s = requests.Session()
        self.s.headers["User-Agent"] = cfg.get("user_agent", "Mozilla/5.0")
        self.s.headers["Accept-Language"] = "ja,en;q=0.5"
        self._last: dict[str, float] = {}

    def get(self, url: str) -> str | None:
        host = urlparse(url).netloc
        wait = self._last.get(host, 0) + self.interval - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.s.get(url, timeout=self.timeout)
            self._last[host] = time.time()
            r.raise_for_status()
            if not r.encoding or r.encoding.lower() == "iso-8859-1":
                r.encoding = r.apparent_encoding
            return r.text
        except requests.RequestException as e:
            print(f"  ! 取得失敗 {url}: {e}")
            return None


def links_from_rss(xml_text: str) -> list[tuple[str, str]]:
    out = []
    try:
        root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return out
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        title, link = "", ""
        for ch in el:
            t = ch.tag.split("}")[-1]
            if t == "title":
                title = (ch.text or "").strip()
            elif t == "link":
                link = (ch.text or ch.get("href") or "").strip()
        if link:
            out.append((title, link))
    return out


def links_from_html(html: str, base: str, keywords: list[str], selector: str | None = None) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    scope = soup.select(selector) if selector else [soup]
    kw = re.compile("|".join(map(re.escape, keywords)))
    seen, out = set(), []
    for node in scope:
        for a in node.find_all("a", href=True):
            text = a.get_text(" ", strip=True)
            href = urljoin(base, a["href"])
            if not href.startswith("http") or href in seen:
                continue
            if selector or (kw.search(text) and len(text) >= 8):
                seen.add(href)
                out.append((text, href))
    return out


def run(con, sources_cfg: dict, limit: int | None = None) -> int:
    f = Fetcher(sources_cfg.get("fetch", {}))
    keywords = sources_cfg.get("keywords", ["懸賞", "プレゼント"])
    limit = limit or sources_cfg.get("fetch", {}).get("max_details_per_run", 80)
    candidates: list[tuple[str, str, str]] = []  # (source, title, url)

    for src in sources_cfg.get("sources", []):
        print(f"- {src['name']} ({src['type']})")
        if src["type"] == "urls":
            candidates += [(src["name"], "", u) for u in src.get("urls", [])]
            continue
        body = f.get(src["url"])
        if not body:
            continue
        if src["type"] == "rss":
            links = links_from_rss(body)
        else:
            links = links_from_html(body, src["url"], keywords, src.get("link_selector"))
        tf = src.get("title_filter")
        if tf:
            links = [(t, u) for t, u in links if any(k in t for k in tf)]
        print(f"  {len(links)} 件")
        candidates += [(src["name"], t, u) for t, u in links]

    new = 0
    known = {r["url"] for r in con.execute("SELECT url FROM campaigns")}
    todo = [c for c in candidates if c[2] not in known][:limit]
    print(f"詳細取得: {len(todo)} 件（既知 {len(candidates) - len(todo)} 件はスキップ）")
    for source, title, url in todo:
        html = f.get(url)
        if not html:
            continue
        c = extract.extract(html, url)
        if title and len(title) > 5:
            c["title"] = title
        c["source"] = source
        c["score"] = score.score(c)
        if db.upsert(con, c):
            new += 1
            print(f"  + [{c['entry_type']}] {c['title'][:50]} 締切={c['deadline']} 当選={c['winners']}")
    return new
