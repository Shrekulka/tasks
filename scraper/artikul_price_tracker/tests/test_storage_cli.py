import csv

from openpyxl import load_workbook

from price_tracker import cli
from price_tracker.config import Settings
from price_tracker.driver import build_options
from price_tracker.models import ProductSnapshot, Status
from price_tracker.storage import append_history, write_excel


def snaps():
    return [
        ProductSnapshot("1", "wildberries", "u1", Status.OK, name="A", price=1452.0, old_price=4999.0,
                        in_stock=True, seller="S"),
        ProductSnapshot("2", "wildberries", "u2", Status.ERROR, error="timeout"),
    ]


def test_excel_numbers_are_numbers_and_languages(tmp_path):
    for lang, first_header in (("ru", "Артикул"), ("en", "Article"), ("uk", "Артикул")):
        path = write_excel(snaps(), tmp_path / f"{lang}.xlsx", lang)
        ws = load_workbook(path).active
        assert ws["A1"].value == first_header
        assert ws["D2"].value == 4999.0 and ws["E2"].value == 1452.0      # numeric, not '4999₽'
        assert ws["G2"].value == 71.0
    assert load_workbook(tmp_path / "en.xlsx").active["K2"].value == "In stock"
    assert load_workbook(tmp_path / "en.xlsx").active["K3"].value == "No data"


def test_history_appends_with_single_header(tmp_path):
    p = tmp_path / "h.csv"
    append_history(snaps(), p)
    append_history(snaps(), p)
    rows = list(csv.DictReader(p.open(encoding="utf-8")))
    assert len(rows) == 4 and rows[0]["price"] == "1452.0" and rows[1]["status"] == "error"


def test_locked_report_falls_back(tmp_path, monkeypatch):
    import os
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError
        return real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    out = write_excel(snaps(), tmp_path / "r.xlsx", "en")
    assert out.name.startswith("r_") and out.exists()


def test_settings_empty_env_values_are_none(monkeypatch):
    monkeypatch.setenv("TRACKER_PROXY", "")
    monkeypatch.setenv("TRACKER_GECKODRIVER_PATH", "")
    s = Settings(_env_file=None)
    assert s.proxy is None and s.geckodriver_path is None


def test_settings_pause_validation():
    import pytest
    with pytest.raises(ValueError):
        Settings(_env_file=None, min_pause=5, max_pause=1)


def test_firefox_options():
    s = Settings(_env_file=None, headless=True, proxy="127.0.0.1:8080", user_agent="UA/1", locale="ru-RU")
    o = build_options(s)
    assert "-headless" in o.arguments
    assert o.preferences["network.proxy.http_port"] == 8080
    assert o.preferences["general.useragent.override"] == "UA/1"
    assert Settings(_env_file=None).headless is True
    assert "general.useragent.override" not in build_options(Settings(_env_file=None)).preferences


def test_cli_end_to_end_with_stub_driver(tmp_path, monkeypatch):
    """Full main(): args -> scraper (stub browser) -> Excel + CSV, exit code 0."""
    from conftest import FakeDriver, fixture_html
    from price_tracker.marketplaces import ROZETKA
    from price_tracker import scraper as scraper_mod

    page = ("Item", fixture_html("rozetka_jsonld.html"))
    monkeypatch.setattr(scraper_mod, "build_driver",
                        lambda s: FakeDriver({ROZETKA.build_url("591504403"): page}))
    monkeypatch.setattr(scraper_mod.PriceScraper.__init__, "__defaults__",
                        (lambda s: FakeDriver({ROZETKA.build_url("591504403"): page}),
                         lambda s: None, lambda a, b: 0.0))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TRACKER_MIN_PAUSE", "0")
    monkeypatch.setenv("TRACKER_MAX_PAUSE", "0")
    cli.get_settings.cache_clear()
    code = cli.main(["591504403", "-m", "rozetka", "-f", str(tmp_path / "none.txt"), "-l", "en"])
    assert code == 0
    assert (tmp_path / "reports" / "prices_report.xlsx").exists()
    assert (tmp_path / "reports" / "prices_history.csv").exists()


def test_profile_dir_is_passed_to_firefox(tmp_path):
    prof = tmp_path / "profile"
    o = build_options(Settings(_env_file=None, profile_dir=prof))
    assert prof.is_dir()
    assert o.arguments[-2:] == ["-profile", str(prof.resolve())]
    assert "-profile" not in build_options(Settings(_env_file=None)).arguments


def test_new_defaults_are_conservative():
    s = Settings(_env_file=None)
    assert (s.min_pause, s.max_pause, s.challenge_wait, s.profile_dir) == (4.0, 8.0, 120, None)
