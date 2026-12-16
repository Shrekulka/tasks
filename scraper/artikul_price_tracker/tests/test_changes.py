import csv
import shutil

import pytest
from openpyxl import load_workbook

from conftest import FakeDriver, fixture_html
from price_tracker import cli
from price_tracker.changes import DOWN, NEW, SAME, UP, attach_previous, describe, summarize, trend
from price_tracker.marketplaces import ROZETKA
from price_tracker.models import ProductSnapshot, Status
from price_tracker.storage import append_history, load_last_prices, write_excel

KEY = ("foxtrot", "televizoriy-lg-50nu900b6la")


def snap(price, previous=None, status=Status.OK, article="a", marketplace="m", currency="UAH"):
    s = ProductSnapshot(article, marketplace, "u", status, price=price, old_price=price, currency=currency)
    s.previous_price = previous
    return s


# ---- the numbers ---------------------------------------------------------------------------------

@pytest.mark.parametrize("price,previous,kind,change,percent", [
    (22999.0, 23999.0, DOWN, -1000.0, -4.2),
    (110.0, 100.0, UP, 10.0, 10.0),
    (189.0, 189.0, SAME, 0.0, 0.0),
    (50.0, None, NEW, None, None),
])
def test_trend_and_numbers(price, previous, kind, change, percent):
    s = snap(price, previous)
    assert (trend(s), s.price_change, s.price_change_percent) == (kind, change, percent)


def test_no_price_means_no_trend():
    assert trend(snap(None, 5.0)) is None
    assert trend(snap(10.0, 5.0, status=Status.ERROR)) is None


def test_rounding_noise_is_not_a_change():
    assert trend(snap(0.30000000000000004, 0.3)) == SAME


def test_log_lines():
    assert describe(snap(22999.0, 23999.0, article="tv")) == "PRICE DOWN tv: 23999 -> 22999 UAH (-1000, -4.2%)"
    assert describe(snap(110.5, 100.0, article="x", currency=None)) == "PRICE UP x: 100 -> 110.5 (+10.5, +10.5%)"
    assert describe(snap(100.0, 100.0)) is None and describe(snap(100.0, None)) is None


def test_big_numbers_do_not_turn_into_exponents():
    assert "e+" not in describe(snap(1_234_567.5, 2_000_000.0))


def test_summary():
    shots = [snap(1, 2), snap(3, 2), snap(2, 2), snap(5, None), snap(None, None, status=Status.ERROR)]
    assert summarize(shots) == "Price changes: 1 down, 1 up, 1 unchanged, 1 new"
    assert summarize([snap(None, None, status=Status.ERROR)]) is None


def test_attach_uses_marketplace_and_article():
    s = ProductSnapshot("a", "foxtrot", "u", Status.OK, price=1.0)
    attach_previous(s, {("foxtrot", "a"): 5.0, ("rozetka", "a"): 9.0})
    assert s.previous_price == 5.0


# ---- reading the history ---------------------------------------------------------------------------

def test_last_prices_from_the_real_history(tmp_path):
    f = tmp_path / "h.csv"
    shutil.copy("tests/fixtures/prices_history_real.csv", f)          # two real runs, 6 rows
    prices = load_last_prices(f)
    assert prices[KEY] == 22999.0
    assert prices[("foxtrot", "smartfoniy-i-mobilniye-telefoniy-apple-iphone-18-pro-256gb-black")] == 74999.0
    assert len(prices) == 3 and not (tmp_path / "h.csv.bak").exists()   # nothing to migrate


def test_last_row_wins_and_failures_are_ignored(tmp_path):
    f = tmp_path / "h.csv"
    for p, st in ((100.0, Status.OK), (90.0, Status.OK), (None, Status.ERROR)):
        s = ProductSnapshot("a", "m", "u", st, price=p, error=None if st is Status.OK else "boom")
        append_history([s], f)
    assert load_last_prices(f) == {("m", "a"): 90.0}                    # the failed run did not erase it


def test_missing_or_damaged_history_means_nothing_to_compare(tmp_path):
    assert load_last_prices(tmp_path / "nope.csv") == {}
    f = tmp_path / "bad.csv"
    f.write_bytes(b"\xff\xfe\x00garbage")
    assert load_last_prices(f) == {}


def test_a_damaged_price_cell_does_not_hide_other_rows(tmp_path):
    f = tmp_path / "h.csv"
    append_history([ProductSnapshot("a", "m", "u", Status.OK, price=1.0),
                    ProductSnapshot("b", "m", "u", Status.OK, price=2.0)], f)
    f.write_text(f.read_text(encoding="utf-8").replace(",1.0,", ",abc,", 1), encoding="utf-8")
    assert load_last_prices(f)[("m", "b")] == 2.0


def test_old_schema_history_is_migrated_before_reading(tmp_path):
    f = tmp_path / "h.csv"
    f.write_text("scraped_at,marketplace,article,status,name,price,old_price,currency,discount_percent,in_stock,"
                 "seller,url,error\n2026-12-13T15:00:00+00:00,rozetka,5,ok,N,10.0,10.0,UAH,0.0,True,S,u,\n",
                 encoding="utf-8")
    assert load_last_prices(f) == {("rozetka", "5"): 10.0}


# ---- Excel -----------------------------------------------------------------------------------------

def test_excel_shows_previous_price_and_change(tmp_path):
    ws = load_workbook(write_excel([snap(22999.0, 23999.0, article="tv"), snap(5.0, None)],
                                   tmp_path / "r.xlsx", "en")).active
    headers = [c.value for c in ws[1]]
    i = headers.index("Previous price") + 1
    assert headers[i - 1:i + 2] == ["Previous price", "Change", "Change, %"]
    assert [ws.cell(2, i + k).value for k in range(3)] == [23999.0, -1000.0, -4.2]
    assert [ws.cell(3, i + k).value for k in range(3)] == [None, None, None]     # first time seen: empty
    assert "Color10" in ws.cell(2, i + 1).number_format and "Red" in ws.cell(2, i + 1).number_format


def test_history_does_not_store_the_comparison(tmp_path):
    f = tmp_path / "h.csv"
    append_history([snap(1.0, 2.0)], f)
    assert "previous_price" not in f.read_text(encoding="utf-8").splitlines()[0]


# ---- the whole program, two runs ----------------------------------------------------------------------

def _run_with_price(monkeypatch, tmp_path, html_price, capsys):
    from price_tracker import scraper as scraper_mod
    html = fixture_html("rozetka_jsonld.html").replace("106931", html_price).replace("106 931", html_price)
    page = ("Item", html)
    factory = lambda s: FakeDriver({ROZETKA.build_url("591504403"): page})  # noqa: E731
    monkeypatch.setattr(scraper_mod.PriceScraper.__init__, "__defaults__", (factory, lambda s: None, lambda a, b: 0.0))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TRACKER_MIN_PAUSE", "0")
    monkeypatch.setenv("TRACKER_MAX_PAUSE", "0")
    cli.get_settings.cache_clear()
    code = cli.main(["591504403", "-m", "rozetka", "-f", str(tmp_path / "none.txt"), "-l", "en"])
    return code, capsys.readouterr().err


def test_two_runs_report_the_drop(tmp_path, monkeypatch, capsys):
    code, log1 = _run_with_price(monkeypatch, tmp_path, "106931", capsys)
    assert code == 0 and "PRICE" not in log1 and "Price changes: 0 down, 0 up, 0 unchanged, 1 new" in log1

    code, log2 = _run_with_price(monkeypatch, tmp_path, "99999", capsys)
    assert code == 0
    assert "PRICE DOWN 591504403: 106931 -> 99999 UAH (-6932, -6.5%)" in log2
    assert "Price changes: 1 down, 0 up, 0 unchanged, 0 new" in log2
    ws = load_workbook(tmp_path / "reports" / "prices_report.xlsx").active
    headers = [c.value for c in ws[1]]
    row = {h: c.value for h, c in zip(headers, ws[2])}
    assert (row["Previous price"], row["Change"], row["Change, %"]) == (106931.0, -6932.0, -6.5)

    code, log3 = _run_with_price(monkeypatch, tmp_path, "99999", capsys)          # nothing moved
    assert "PRICE" not in log3 and "1 unchanged" in log3
    rows = list(csv.DictReader((tmp_path / "reports" / "prices_history.csv").open(encoding="utf-8")))
    assert [r["price"] for r in rows] == ["106931.0", "99999.0", "99999.0"]


def test_no_history_means_no_comparison(tmp_path, monkeypatch, capsys):
    _run_with_price(monkeypatch, tmp_path, "106931", capsys)
    from price_tracker import scraper as scraper_mod
    cli.get_settings.cache_clear()
    page = ("Item", fixture_html("rozetka_jsonld.html").replace("106931", "1").replace("106 931", "1"))
    monkeypatch.setattr(scraper_mod.PriceScraper.__init__, "__defaults__",
                        (lambda s: FakeDriver({ROZETKA.build_url("591504403"): page}), lambda s: None, lambda a, b: 0.0))
    cli.main(["591504403", "-m", "rozetka", "-f", str(tmp_path / "none.txt"), "--no-history"])
    assert "PRICE" not in capsys.readouterr().err
