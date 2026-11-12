"""キャンペーン詳細ページから締切・当選数・応募方法などを推定する。"""
import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

_Z2H = str.maketrans("０１２３４５６７８９／．：", "0123456789/.:")

PROHIBIT_PATTERNS = [
    r"(自動|機械的|プログラム|ツール|ボット|bot).{0,15}(応募|登録|投稿).{0,20}(禁止|無効|お断り|認め)",
    r"(応募|登録).{0,10}(自動化|自動送信).{0,15}(禁止|無効)",
]

ENTRY_TYPE_RULES = [
    ("closed", r"(レシート|購入者|シリアル(番号|コード)|応募券|バーコード|対象商品を(ご)?購入)"),
    ("hagaki", r"(はがき|ハガキ|葉書|官製).{0,20}(応募|ご応募|送付|郵送)"),
    ("x", r"(フォロー\s*(＆|&|して|・|と|\+)?\s*(リポスト|RT|リツイート|引用)|公式\s*(X|Twitter)\s*(アカウント)?\s*を?\s*フォロー)"),
    ("instagram", r"(インスタグラム|Instagram).{0,30}(フォロー|いいね)"),
    ("line", r"(LINE|ライン).{0,15}(友だち|友達)(追加|登録)"),
    ("web", r"(応募フォーム|応募ページ|フォームから|WEB応募|Web応募|ウェブ応募|応募する|応募はこちら)"),
]

FORM_LINK_TEXT = re.compile(r"(応募(する|はこちら|フォーム|ページ)|今すぐ応募|エントリー|応募画面)")


def norm(s: str) -> str:
    return (s or "").translate(_Z2H)


def parse_deadline(text: str, today: date | None = None) -> str | None:
    today = today or date.today()
    t = norm(text)
    # 「締切」「応募期間」「〆」「まで」近辺の日付を優先
    windows = [m.end() for m in re.finditer(r"(締め?切り?|〆切?|応募期間|募集期間|キャンペーン期間|期限)", t)]
    candidates = []
    date_re = re.compile(r"(?:(20\d{2})\s*[年/.\-]\s*)?(\d{1,2})\s*[月/.\-]\s*(\d{1,2})\s*日?")
    spans = [t[w:w + 80] for w in windows]
    for chunk in spans:
        found = list(date_re.finditer(chunk))
        if not found:
            continue
        pick = found[0]
        # 期間表記「A〜B」なら終了日 B を採用
        if len(found) > 1 and re.search(r"[～〜~\-ー]", chunk[found[0].end():found[1].start()]):
            pick = found[1]
        candidates.append(pick)
    if not candidates:
        m = re.search(r"((?:20\d{2}\s*[年/.]\s*)?\d{1,2}\s*[月/]\s*\d{1,2}\s*日?)[^。\n]{0,10}(まで|締切|〆)", t)
        if m:
            candidates.append(date_re.search(m.group(1)))
    for m in candidates:
        if not m:
            continue
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        try:
            if y:
                dt = date(int(y), mo, d)
            else:
                dt = date(today.year, mo, d)
                if (today - dt).days > 60:  # 年なし表記で過去日なら翌年とみなす
                    dt = date(today.year + 1, mo, d)
            return dt.isoformat()
        except ValueError:
            continue
    return None


def parse_winners(text: str) -> int | None:
    t = norm(text).replace(",", "")
    nums = []
    for m in re.finditer(r"(?:合計|計|総計)?\s*(\d{1,6})\s*(?:名|人|組)\s*様?", t):
        nums.append(int(m.group(1)))
    for m in re.finditer(r"(?:合計|計)\s*(\d{1,6})\s*(?:名|人|組)", t):
        return int(m.group(1))
    return max(nums) if nums else None


def parse_prize(soup: BeautifulSoup, text: str) -> str | None:
    t = norm(text)
    m = re.search(r"(?:賞品|プレゼント内容|景品)\s*[:：】\]]?\s*([^\n。]{2,60})", t)
    if m:
        return m.group(1).strip()
    m = re.search(r"([^\n。、]{2,40})を?\s*(?:抽選で)?\s*\d+\s*名様?に", t)
    return m.group(1).strip() if m else None


def detect_entry_type(text: str, has_form: bool = False) -> str:
    """本文テキストのみで判定（共有ボタン等の HTML 由来の誤検出を避ける）。"""
    for kind, pat in ENTRY_TYPE_RULES:
        if kind == "web" and has_form:
            return "web"
        if re.search(pat, text, re.I):
            return kind
    return "web" if has_form else "unknown"


def find_form_url(soup: BeautifulSoup, base_url: str) -> str | None:
    if soup.find("form") and soup.find("input", attrs={"type": re.compile("email|text|tel", re.I)}):
        return base_url
    for a in soup.find_all("a", href=True):
        if FORM_LINK_TEXT.search(a.get_text(" ", strip=True)):
            return urljoin(base_url, a["href"])
    return None


def is_prohibited(text: str) -> bool:
    t = norm(text)
    return any(re.search(p, t, re.I) for p in PROHIBIT_PATTERNS)


def extract(html: str, url: str, today: date | None = None) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = (soup.title.get_text(strip=True) if soup.title else "") or (
        soup.h1.get_text(strip=True) if soup.h1 else url)
    text = soup.get_text("\n", strip=True)
    form_url = find_form_url(soup, url)
    return {
        "url": url,
        "title": title[:200],
        "prize": parse_prize(soup, text),
        "winners": parse_winners(text),
        "deadline": parse_deadline(text, today),
        "entry_type": detect_entry_type(text, has_form=form_url == url),
        "form_url": form_url,
        "prohibited": int(is_prohibited(text)),
    }
