import functools
import http.server
import threading
from datetime import date
from pathlib import Path

import pytest

from kensho import apply, collect, db, extract, score

FX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 12)
PROFILE = {
    "last_name": "山田", "first_name": "太郎", "last_name_kana": "ヤマダ", "first_name_kana": "タロウ",
    "email": "t@example.com", "tel": "090-1234-5678", "zip": "100-0001", "prefecture": "東京都",
    "city": "千代田区", "address1": "千代田1-1", "birthday": "1995-01-30", "gender": "男性",
}


def test_extract_campaign():
    c = extract.extract((FX / "campaign.html").read_text(), "http://h/campaign.html", TODAY)
    assert c["deadline"] == "2026-11-30"
    assert c["winners"] == 100
    assert c["entry_type"] == "web"  # 共有リンク(twitter intent)で X と誤判定しない
    assert c["form_url"] == "http://h/form.html"
    assert c["prize"].startswith("新商品お試しセット")
    assert c["prohibited"] == 0


def test_extract_x_campaign_and_year_rollover():
    c = extract.extract((FX / "x_campaign.html").read_text(), "http://h/x", TODAY)
    assert c["entry_type"] == "x"
    assert c["deadline"] == "2026-12-05"
    assert c["winners"] == 10
    assert extract.parse_deadline("締切：1月10日", date(2026, 11, 12)) == "2027-01-10"


def test_prohibited():
    assert extract.is_prohibited((FX / "prohibited.html").read_text())
    assert not extract.is_prohibited("自動車が当たるキャンペーン。応募は1人1回まで。")


def test_score_order():
    web = score.score({"entry_type": "web", "winners": 100, "deadline": "2026-11-30", "form_url": "x"}, TODAY)
    x = score.score({"entry_type": "x", "winners": 1, "deadline": "2026-11-30"}, TODAY)
    expired = score.score({"entry_type": "web", "deadline": "2026-11-01"}, TODAY)
    assert web > x > expired


def test_links_from_rss_and_html():
    rss = """<?xml version="1.0"?><rss><channel><item><title>抽選で5名様</title><link>https://a/1</link></item></channel></rss>"""
    assert collect.links_from_rss(rss) == [("抽選で5名様", "https://a/1")]
    html = "<a href='/p/1'>抽選で10名様にプレゼント</a><a href='/about'>会社概要</a>"
    assert collect.links_from_html(html, "https://s/", ["プレゼント"]) == [("抽選で10名様にプレゼント", "https://s/p/1")]


def test_db_roundtrip(tmp_path):
    con = db.connect(tmp_path / "k.db")
    assert db.upsert(con, {"url": "u", "title": "t", "score": 1.0})
    assert not db.upsert(con, {"url": "u", "title": "t2"})
    db.set_status(con, "u", "applied")
    r = con.execute("SELECT * FROM campaigns").fetchone()
    assert r["status"] == "applied" and r["title"] == "t2" and r["applied_at"]


@pytest.fixture(scope="module")
def server():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(FX))
    h.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def page():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        import os
        exe = os.environ.get("KENSHO_CHROMIUM")  # 例: /opt/pw-browsers/chromium-1243/chrome-linux/chrome
        b = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
        p = b.new_page()
        yield p
        b.close()


def test_apply_full_flow(server, page, tmp_path):
    values = apply.profile_values(PROFILE)
    status, note = apply.apply_one(page, f"{server}/form.html", values, True, tmp_path)
    assert status == "applied", note
    for k in ("last_name", "first_name", "last_name_kana", "first_name_kana", "email", "email_confirm",
              "zip", "prefecture", "address1", "tel", "gender", "agree"):
        assert k in note, k


def test_apply_dry_run_fills_fields(server, page, tmp_path):
    status, note = apply.apply_one(page, f"{server}/form.html", apply.profile_values(PROFILE), False, tmp_path)
    assert status == "new" and "ドライラン" in note
    assert page.input_value("[name=zip1]") == "100" and page.input_value("[name=zip2]") == "0001"
    assert page.input_value("[name=pref]") == "13"
    assert page.input_value("[name=sei]") == "山田" and page.input_value("[name=mei_kana]") == "タロウ"
    assert page.is_checked("[name=sex][value='1']")
    assert page.input_value("[name=address]") == "千代田区千代田1-1"


def test_apply_captcha_and_prohibited(server, page, tmp_path):
    v = apply.profile_values(PROFILE)
    assert apply.apply_one(page, f"{server}/captcha.html", v, True, tmp_path)[0] == "manual"
    assert apply.apply_one(page, f"{server}/prohibited.html", v, True, tmp_path)[0] == "skipped"


def test_address_merged_when_form_lacks_city():
    v = apply._adjust_address({"prefecture": "東京都", "city": "千代田区", "address1": "千代田1-1", "address2": "101"},
                              {"prefecture", "address1"})
    assert v["address1"] == "千代田区千代田1-1 101"
