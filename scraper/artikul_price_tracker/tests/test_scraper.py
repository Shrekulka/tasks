import pytest
from selenium.common.exceptions import TimeoutException, WebDriverException

from conftest import FakeDriver, fixture_html
from price_tracker.marketplaces import WILDBERRIES
from price_tracker.models import Status
from price_tracker.scraper import PriceScraper

OK_PAGE = ("Item", fixture_html("product_discount.html"))
SOLD_OUT = ("Item", fixture_html("product_sold_out.html"))
BLOCKED = ("Почти готово...", "<html><body>wait</body></html>")
NOT_FOUND = ("Страница не найдена", "<html><body>404</body></html>")
EMPTY = ("Item", "<html><body></body></html>")


def url(article):
    return WILDBERRIES.build_url(article)


def make(settings, pages, factory=None):
    driver = FakeDriver(pages)
    sleeps = []
    scraper = PriceScraper(settings, WILDBERRIES, driver_factory=factory or (lambda s: driver),
                           sleep=sleeps.append, uniform=lambda a, b: 0.0)
    return scraper, driver, sleeps


def test_success_and_batch_isolation(settings):
    pages = {url("1"): OK_PAGE, url("2"): RuntimeError("boom"), url("3"): SOLD_OUT}
    scraper, _, _ = make(settings, pages)
    with scraper:
        res = list(scraper.iter_scrape(["1", "2", "3"]))
    assert [r.status for r in res] == [Status.OK, Status.ERROR, Status.OK]
    assert res[0].price == 1452.0 and res[2].in_stock is False
    assert "RuntimeError" in res[1].error          # one bad article did not kill the batch


def test_retry_then_success(settings):
    pages = {url("1"): [TimeoutException("slow"), OK_PAGE]}
    scraper, driver, sleeps = make(settings, pages)
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.OK and len(driver.visited) == 2


def test_not_found_is_not_retried(settings):
    scraper, driver, _ = make(settings, {url("1"): NOT_FOUND})
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.NOT_FOUND and len(driver.visited) == 1


def test_missing_page_times_out_as_error(settings):
    scraper, driver, _ = make(settings, {url("1"): EMPTY})
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.ERROR and "did not render" in snap.error
    assert len(driver.visited) == settings.max_retries


def test_driver_recreated_after_browser_crash(settings):
    drivers = []

    def factory(_):
        pages = {url("1"): [WebDriverException("session died")]} if not drivers else {url("1"): OK_PAGE}
        drivers.append(FakeDriver(pages))
        return drivers[-1]

    scraper, _, _ = make(settings, {}, factory=factory)
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.OK
    assert len(drivers) == 2 and drivers[0].quit_called      # crashed one was disposed


def test_abort_after_consecutive_blocks(settings):
    pages = {url(str(i)): BLOCKED for i in range(1, 6)}
    scraper, _, _ = make(settings, pages)
    with scraper:
        res = list(scraper.iter_scrape([str(i) for i in range(1, 6)]))
    assert len(res) == settings.abort_after_blocks == 3
    assert all(r.status is Status.BLOCKED for r in res)


def test_pauses_between_articles_only(settings):
    pages = {url("1"): OK_PAGE, url("2"): OK_PAGE}
    scraper, _, sleeps = make(settings, pages)
    with scraper:
        list(scraper.iter_scrape(["1", "2"]))
    assert sleeps == [0.0]                                  # one pause for two articles


def test_driver_quit_on_exit(settings):
    scraper, driver, _ = make(settings, {})
    with scraper:
        pass
    assert driver.quit_called


# Exact message Firefox produced in a real run when wildberries.ru was unreachable.
NETERROR = WebDriverException(
    "Reached error page: about:neterror?e=connectionFailure&u=https%3A//www.wildberries.ru/catalog/1/"
    "detail.aspx&c=UTF-8&captivePortalState=unknown&d=Firefox%20can%E2%80%99t%20establish%20a%20connection")


def test_network_error_is_unreachable_and_browser_is_not_restarted(settings):
    created = []

    def factory(_):
        created.append(FakeDriver({url("1"): [NETERROR, NETERROR, NETERROR]}))
        return created[-1]

    scraper, _, _ = make(settings, {}, factory=factory)
    with scraper:
        snap = scraper.fetch("1")
        assert len(created) == 1 and not created[0].quit_called   # healthy browser kept alive
    assert snap.status is Status.UNREACHABLE
    assert "connectionFailure" in snap.error and "VPN" in snap.error
    assert "about:neterror" not in snap.error          # no giant URL in the report
    assert len(created[0].visited) == settings.max_retries    # but the request was retried


def test_abort_after_consecutive_unreachable(settings):
    pages = {url(str(i)): [NETERROR] * 3 for i in range(1, 6)}
    scraper, _, _ = make(settings, pages)
    with scraper:
        res = list(scraper.iter_scrape([str(i) for i in range(1, 6)]))
    assert len(res) == 3 and all(r.status is Status.UNREACHABLE for r in res)


def test_recovery_after_network_comes_back(settings):
    pages = {url("1"): [NETERROR, OK_PAGE]}
    scraper, _, _ = make(settings, pages)
    with scraper:
        assert scraper.fetch("1").status is Status.OK


def test_debug_html_saved_when_layout_is_unknown(settings):
    from price_tracker.marketplaces import ROZETKA
    page = ("Item", fixture_html("rozetka_unknown_layout.html"))
    driver = FakeDriver({ROZETKA.build_url("7"): [page, page, page]})
    scraper = PriceScraper(settings, ROZETKA, driver_factory=lambda s: driver,
                           sleep=lambda x: None, uniform=lambda a, b: 0.0)
    with scraper:
        snap = scraper.fetch("7")
    assert snap.status is Status.ERROR
    dump = settings.debug_dir / "rozetka_7.html"
    assert dump.exists() and "brand-new-design" in dump.read_text(encoding="utf-8")


def test_debug_dump_can_be_disabled(settings):
    from price_tracker.marketplaces import ROZETKA
    settings = settings.model_copy(update={"debug_dir": None})
    page = ("Item", fixture_html("rozetka_unknown_layout.html"))
    driver = FakeDriver({ROZETKA.build_url("7"): [page] * 3})
    scraper = PriceScraper(settings, ROZETKA, driver_factory=lambda s: driver,
                           sleep=lambda x: None, uniform=lambda a, b: 0.0)
    with scraper:
        assert scraper.fetch("7").status is Status.ERROR      # no crash without a debug dir


# ---- security-check ("Cloudflare") handling ---------------------------------------------------

from price_tracker.marketplaces import ROZETKA  # noqa: E402

UK_CHECK = ("Rozetka", "<html><body><h1>rozetka.com.ua</h1><p>Триває перевірка безпеки</p>"
                       "<p>На цьому вебсайті використовується сервіс безпеки для захисту від зловмисних ботів.</p>"
                       "</body></html>")
ROZ_OK = ("Item", fixture_html("rozetka_jsonld.html"))


def rurl(article):
    return ROZETKA.build_url(article)


def make_roz(settings, pages, sleep=None):
    driver = FakeDriver(pages)
    sleeps = []

    def default_sleep(seconds):
        sleeps.append(seconds)
        if sleep:
            sleep(seconds, driver, sleeps)

    scraper = PriceScraper(settings, ROZETKA, driver_factory=lambda s: driver,
                           sleep=default_sleep, uniform=lambda a, b: 0.0)
    return scraper, driver, sleeps


def test_localized_security_check_is_detected_by_page_text_not_title(settings):
    """Real run: the check page had a non-English title, so it was misread as 'outdated selectors'."""
    scraper, _, _ = make_roz(settings, {rurl("1"): [UK_CHECK] * 3})
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.BLOCKED and "security-check" in snap.error


def test_headless_never_waits_for_a_human(settings):
    scraper, _, sleeps = make_roz(settings, {rurl("1"): [UK_CHECK] * 3})
    with scraper:
        scraper.fetch("1")
    assert 1 not in sleeps


def test_visible_browser_waits_for_the_person_to_pass_the_check(settings):
    settings = settings.model_copy(update={"headless": False, "challenge_wait": 10})

    def person_ticks_checkbox(seconds, driver, sleeps):
        if sleeps.count(1) == 3:                      # after 3 polling seconds the check is passed
            driver.title, driver.page_source = ROZ_OK

    scraper, _, sleeps = make_roz(settings, {rurl("1"): [UK_CHECK]}, sleep=person_ticks_checkbox)
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.OK and snap.price == 106931.0
    assert sleeps.count(1) == 3


def test_gives_up_waiting_once_and_does_not_block_the_person_again(settings):
    settings = settings.model_copy(update={"headless": False, "challenge_wait": 3})
    scraper, _, sleeps = make_roz(settings, {rurl("1"): [UK_CHECK] * 3})
    with scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.BLOCKED
    assert sleeps.count(1) == 3                       # waited in attempt 1 only, not 3 x 3 s


def test_blocked_retries_back_off_five_times_longer(settings):
    settings = settings.model_copy(update={"retry_backoff": 1.0})
    scraper, _, sleeps = make_roz(settings, {rurl("1"): [UK_CHECK] * 3})
    with scraper:
        scraper.fetch("1")
    assert sleeps == [5.0, 10.0]


def test_expected_failures_do_not_log_a_traceback(settings, caplog):
    import logging
    page = ("Item", fixture_html("rozetka_unknown_layout.html"))
    scraper, _, _ = make_roz(settings, {rurl("1"): [page] * 3})
    with caplog.at_level(logging.ERROR), scraper:
        snap = scraper.fetch("1")
    assert snap.status is Status.ERROR and "selectors" in snap.error
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not snap.error.startswith("ScrapeError")


def test_browser_start_is_retried_once(settings):
    attempts = []

    def flaky_factory(_):
        attempts.append(1)
        if len(attempts) == 1:
            raise WebDriverException("Process unexpectedly closed with status 0")
        return FakeDriver({})

    scraper = PriceScraper(settings, ROZETKA, driver_factory=flaky_factory,
                           sleep=lambda s: None, uniform=lambda a, b: 0.0)
    with scraper:
        pass
    assert len(attempts) == 2


def test_browser_start_failure_is_raised_after_all_attempts(settings):
    def broken(_):
        raise WebDriverException("no firefox")

    scraper = PriceScraper(settings, ROZETKA, driver_factory=broken,
                           sleep=lambda s: None, uniform=lambda a, b: 0.0)
    with pytest.raises(WebDriverException):
        scraper.__enter__()
