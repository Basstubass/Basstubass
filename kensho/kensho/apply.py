"""Web フォーム懸賞の自動入力・自動送信（Playwright）。

安全策:
- 規約に「自動応募禁止」の記載があればスキップ
- CAPTCHA / ログイン必須を検知したら 'manual' に回す（突破はしない）
- X / LINE / Instagram 等の SNS 応募は自動操作しない（各規約で禁止・凍結リスク）
- 1キャンペーン1回、1日の上限・送信間隔あり
- 既定はドライラン（入力のみ・送信しない）。--submit で実送信
"""
import os
import re
import time
from datetime import date
from pathlib import Path

from . import db, extract

# 項目名の手がかり（name/id/label/placeholder/autocomplete を連結した文字列に対して照合）
FIELD_RULES: list[tuple[str, str]] = [
    ("email_confirm", r"(mail.*(conf|check|again|re)|mail_?2|(確認|再入力).*メール|メール.*(確認|再入力))"),
    ("email", r"(e-?mail|メール)"),
    ("last_name_kana", r"(sei.*kana|kana.*sei|last.*kana|kana.*last|セイ|(姓|苗字).*(カナ|かな|フリガナ|ふりがな))"),
    ("first_name_kana", r"(mei.*kana|kana.*mei|first.*kana|kana.*first|メイ|名.*(カナ|かな|フリガナ|ふりがな))"),
    ("name_kana", r"(kana|フリガナ|ふりがな|カナ)"),
    ("last_name", r"(family-name|last.?name|lname|name_?sei|\bsei\b|姓|苗字)"),
    ("first_name", r"(given-name|first.?name|fname|name_?mei|\bmei\b|^名$|名（名）|お名前（名）)"),
    ("name", r"(\bname\b|氏名|お名前|名前)"),
    ("zip", r"(postal|zip|post.?code|郵便)"),
    ("prefecture", r"(pref|address-level1|都道府県)"),
    ("city", r"(city|address-level2|市区町村)"),
    ("address2", r"(address2|address-line2|building|建物|マンション|部屋)"),
    ("address1", r"(address|addr|street|番地|住所)"),
    ("tel", r"(tel|phone|電話)"),
    ("birth_year", r"(birth.*y|byear|生年|年$)"),
    ("birth_month", r"(birth.*m|bmonth|月$)"),
    ("birth_day", r"(birth.*d|bday|日$)"),
    ("birthday", r"(birth|生年月日|bday)"),
    ("gender", r"(gender|sex|性別)"),
    ("job", r"(job|occupation|職業)"),
    ("age", r"(\bage\b|年齢)"),
]

AGREE_RE = re.compile(r"(同意|agree|規約|個人情報|プライバシー|承諾|確認しました)", re.I)
SUBMIT_RE = re.compile(r"(応募|送信|確認|次へ|エントリー|submit|confirm|send|登録)", re.I)
FINAL_RE = re.compile(r"(応募|送信|確定|完了|submit|send|登録)", re.I)
DONE_RE = re.compile(r"(応募(が)?(完了|受け?付け)|ご応募ありがとう|送信(が)?完了|受け?付けました|ありがとうございました|thank you)", re.I)
BACK_RE = re.compile(r"(戻る|修正|back|reset|クリア)", re.I)
CAPTCHA_SEL = "iframe[src*='recaptcha'], iframe[src*='hcaptcha'], .g-recaptcha, .h-captcha, iframe[src*='turnstile'], .cf-turnstile, img[src*='captcha']"
LOGIN_RE = re.compile(r"(ログインして(ください|応募)|会員登録が必要|ログインが必要)")


def profile_values(p: dict) -> dict:
    v = dict(p)
    v["name"] = f"{p.get('last_name', '')} {p.get('first_name', '')}".strip()
    v["name_kana"] = f"{p.get('last_name_kana', '')} {p.get('first_name_kana', '')}".strip()
    v["email_confirm"] = p.get("email", "")
    bd = str(p.get("birthday") or "")
    if re.match(r"\d{4}-\d{2}-\d{2}", bd):
        y, m, d = bd.split("-")
        v.update(birth_year=y, birth_month=str(int(m)), birth_day=str(int(d)), birthday=bd)
        t = date.today()
        v["age"] = str(t.year - int(y) - ((t.month, t.day) < (int(m), int(d))))
    return {k: str(val) for k, val in v.items() if val is not None and not isinstance(val, dict)}


def classify(desc: str) -> str | None:
    for key, pat in FIELD_RULES:
        if re.search(pat, desc, re.I):
            return key
    return None


DESCRIBE_JS = """
(el) => {
  const parts = [el.name, el.id, el.getAttribute('placeholder'), el.getAttribute('autocomplete'),
                 el.getAttribute('aria-label')];
  if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) parts.push(l.innerText); }
  const wrap = el.closest('label'); if (wrap) parts.push(wrap.innerText);
  const row = el.closest('tr, dl, li, .form-group, .row, fieldset, p, div');
  if (row) { const th = row.querySelector('th, dt, legend, label, .label'); if (th) parts.push(th.innerText); }
  return parts.filter(Boolean).join(' | ').slice(0, 300);
}
"""


def _adjust_address(values: dict, keys: set) -> dict:
    """フォームに無い住所項目は、住所欄にまとめて入れる。"""
    v = dict(values)
    addr = v.get("address1", "")
    if "address2" not in keys and v.get("address2"):
        addr = f"{addr} {v['address2']}"
    if "city" not in keys:
        addr = v.get("city", "") + addr
    if "prefecture" not in keys:
        addr = v.get("prefecture", "") + addr
    v["address1"] = addr
    return v


def fill_page(page, values: dict) -> list[str]:
    filled = []
    elements = page.query_selector_all("input, select, textarea")
    keys = set()
    for el in elements:
        try:
            keys.add(classify(el.evaluate(DESCRIBE_JS)))
        except Exception:
            pass
    values = _adjust_address(values, keys)
    for el in elements:
        try:
            if not el.is_visible() and el.get_attribute("type") not in ("checkbox", "radio"):
                continue
            typ = (el.get_attribute("type") or el.evaluate("e => e.tagName.toLowerCase()")).lower()
            if typ in ("hidden", "submit", "button", "image", "file", "password", "reset"):
                continue
            desc = el.evaluate(DESCRIBE_JS)
            if typ == "checkbox":
                if AGREE_RE.search(desc) and not el.is_checked():
                    el.check(force=True)
                    filled.append("agree")
                continue
            key = classify(desc)
            if not key or key not in values:
                continue
            val = values[key]
            if typ == "radio":
                label = el.evaluate("e => (e.closest('label')?.innerText || document.querySelector(`label[for='${e.id}']`)?.innerText || e.value || '')")
                label = (label or "").strip()
                if val and label and (val in label or (len(label) <= 3 and val.startswith(label))):
                    el.check(force=True)
                    filled.append(key)
                continue
            if typ == "select":
                opts = el.evaluate("e => [...e.options].map(o => [o.value, o.text.trim()])")
                for ov, ot in opts:
                    if val in (ov, ot) or (ot and ot.rstrip("年月日歳") == val):
                        el.select_option(value=ov)
                        filled.append(key)
                        break
                continue
            if el.input_value():
                continue
            if key == "zip" and (el.get_attribute("maxlength") in ("3", "4")):
                part = val.replace("-", "")
                val = part[:3] if el.get_attribute("maxlength") == "3" else part[3:]
            elif key == "zip" and el.get_attribute("maxlength") == "7":
                val = val.replace("-", "")
            if key == "tel" and el.get_attribute("maxlength") in ("10", "11"):
                val = val.replace("-", "")
            el.fill(val)
            filled.append(key)
        except Exception as e:  # 1項目の失敗で全体を止めない
            print(f"    (項目スキップ: {e.__class__.__name__})")
    return filled


def click_submit(page, final: bool = False) -> bool:
    pat = FINAL_RE if final else SUBMIT_RE
    for el in page.query_selector_all("button, input[type=submit], input[type=image], a.btn, a.button, [role=button]"):
        try:
            label = (el.inner_text() if el.evaluate("e => e.tagName") != "INPUT"
                     else (el.get_attribute("value") or el.get_attribute("alt") or "")).strip()
            if el.is_visible() and pat.search(label) and not BACK_RE.search(label):
                el.click()
                return True
        except Exception:
            continue
    return False


def apply_one(page, url: str, values: dict, submit: bool, shot_dir: Path, skip_prohibited=True) -> tuple[str, str]:
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1500)
    text = page.inner_text("body")
    if skip_prohibited and extract.is_prohibited(text):
        return "skipped", "規約に自動応募禁止の記載"
    if LOGIN_RE.search(text):
        return "manual", "ログイン/会員登録が必要"
    if page.query_selector(CAPTCHA_SEL):
        return "manual", "CAPTCHA あり（手動で応募してください）"
    if not page.query_selector("form input, form textarea, form select"):
        return "manual", "応募フォームが見つからない"

    filled = fill_page(page, values)
    shot = shot_dir / (re.sub(r"[^\w]+", "_", url)[-80:] + ".png")
    page.screenshot(path=str(shot), full_page=True)
    if len([f for f in filled if f != "agree"]) < 2:
        return "manual", f"入力できた項目が少ない: {filled}"
    if not submit:
        return "new", f"ドライラン: 入力 {filled} / {shot.name}"

    for step in range(3):  # 入力 → 確認画面 → 完了 まで最大3遷移
        if not click_submit(page, final=step > 0):
            break
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(2000)
        if page.query_selector(CAPTCHA_SEL):
            return "manual", "送信時に CAPTCHA"
        if DONE_RE.search(page.inner_text("body")):
            page.screenshot(path=str(shot.with_suffix(".done.png")), full_page=True)
            return "applied", f"応募完了 ({filled})"
    page.screenshot(path=str(shot.with_suffix(".fail.png")), full_page=True)
    return "failed", "完了画面を確認できず（スクショを確認）"


def run(con, profile: dict, submit=False, headed=False, limit=None, url=None, data_dir="data"):
    from playwright.sync_api import sync_playwright

    cfg = profile.get("apply", {})
    limit = limit or cfg.get("daily_limit", 30)
    interval = cfg.get("min_interval_sec", 20) if not url else 0
    values = profile_values(profile)
    shot_dir = Path(data_dir) / "screenshots"
    shot_dir.mkdir(parents=True, exist_ok=True)

    if url:
        rows = con.execute("SELECT * FROM campaigns WHERE url=? OR form_url=?", (url, url)).fetchall() or \
            [{"url": url, "form_url": url, "title": url}]
    else:
        done_today = con.execute(
            "SELECT COUNT(*) FROM campaigns WHERE status='applied' AND date(applied_at)=date('now','localtime')"
        ).fetchone()[0]
        limit = max(0, limit - done_today)
        rows = con.execute(
            """SELECT * FROM campaigns WHERE status='new' AND entry_type IN ('web','unknown')
               AND form_url IS NOT NULL AND prohibited=0 AND score > 0
               AND (deadline IS NULL OR deadline >= date('now','localtime'))
               ORDER BY score DESC LIMIT ?""", (limit,)).fetchall()
    print(f"対象 {len(rows)} 件 ({'送信あり' if submit else 'ドライラン'})")

    with sync_playwright() as pw:
        exe = os.environ.get("KENSHO_CHROMIUM")  # 任意: 既存の Chrome/Chromium を使う場合
        browser = pw.chromium.launch(headless=not headed, **({"executable_path": exe} if exe else {}))
        ctx = browser.new_context(locale="ja-JP")
        for i, r in enumerate(rows):
            page = ctx.new_page()
            target = r["form_url"] or r["url"]
            print(f"[{i + 1}/{len(rows)}] {(r['title'] or '')[:50]}\n    {target}")
            try:
                status, note = apply_one(page, target, values, submit, shot_dir, cfg.get("skip_if_prohibited", True))
            except Exception as e:
                status, note = "failed", f"{e.__class__.__name__}: {str(e)[:120]}"
            print(f"    → {status}: {note}")
            if status != "new" and "status" in r.keys():
                db.set_status(con, r["url"], status, note)
            page.close()
            if submit and i < len(rows) - 1:
                time.sleep(interval)
        browser.close()
