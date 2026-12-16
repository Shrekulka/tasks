"""Command-line entry point: ``python -m price_tracker``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Sequence

from .changes import attach_previous, describe, summarize
from .config import Settings, get_settings
from .inputs import load_articles
from .logging_setup import setup_logging
from .marketplaces import get_marketplace
from .models import ProductSnapshot, Status
from .scraper import PriceScraper
from .storage import append_history, load_last_prices, write_excel

log = logging.getLogger("price_tracker")

EXIT_OK, EXIT_PARTIAL, EXIT_FATAL = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="price_tracker", description="Scrape marketplace prices by article.")
    p.add_argument("articles", nargs="*", help="article numbers or product URLs (added to the input file)")
    p.add_argument("-f", "--file", type=Path, help="input file (default: TRACKER_INPUT_FILE)")
    p.add_argument("-o", "--output", type=Path, help="Excel report path (default: TRACKER_OUTPUT_FILE)")
    p.add_argument("-m", "--marketplace", help="marketplace name (default: TRACKER_MARKETPLACE)")
    p.add_argument("-l", "--language", choices=("ru", "en", "uk"), help="report language")
    p.add_argument("--no-headless", action="store_true", help="show the browser window")
    p.add_argument("--no-history", action="store_true", help="do not append to the CSV history")
    p.add_argument("--save-html", action="store_true", help="save every fetched page to the debug directory")
    p.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    return p


def apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    """CLI flags beat .env, .env beats defaults. Uses model_copy: no globals are mutated."""
    updates: dict = {}
    if args.file:
        updates["input_file"] = args.file
    if args.output:
        updates["output_file"] = args.output
    if args.marketplace:
        updates["marketplace"] = args.marketplace
    if args.language:
        updates["report_language"] = args.language
    if args.no_headless:
        updates["headless"] = False
    if args.no_history:
        updates["history_file"] = None
    if args.save_html:
        updates["save_html"] = True
    if args.log_level:
        updates["log_level"] = args.log_level
    return settings.model_copy(update=updates)


def save_results(results: Sequence[ProductSnapshot], settings: Settings) -> None:
    """Persist what we have. Each sink is independent: one failing does not lose the other."""
    try:
        saved = write_excel(results, settings.output_file, settings.report_language)
        log.info("Report saved: %s", saved)
    except Exception:  # noqa: BLE001
        log.exception("Could not write the Excel report")
    if settings.history_file:
        try:
            append_history(results, settings.history_file)
            log.info("History appended: %s", settings.history_file)
        except Exception:  # noqa: BLE001
            log.exception("Could not append to the CSV history")


def run(settings: Settings, articles: Sequence[str]) -> int:
    marketplace = get_marketplace(settings.marketplace)
    results: list[ProductSnapshot] = []
    # Read BEFORE this run is appended to the history, otherwise a product is compared with itself.
    previous = load_last_prices(settings.history_file) if settings.history_file else {}
    try:
        with PriceScraper(settings, marketplace) as scraper:
            for snapshot in scraper.iter_scrape(articles):
                results.append(snapshot)
                attach_previous(snapshot, previous)
                if snapshot.status is Status.OK:
                    log.info("OK  %s | %s | %s -> %s %s", snapshot.article, snapshot.name,
                             snapshot.old_price, snapshot.price, snapshot.currency or "")
                    if change := describe(snapshot):
                        log.info(change)
                else:
                    log.warning("%s  %s | %s", snapshot.status.value.upper(), snapshot.article, snapshot.error)
    except KeyboardInterrupt:
        log.warning("Interrupted - saving what has been collected so far")
    except Exception:  # noqa: BLE001 - e.g. Firefox/geckodriver not installed
        log.exception("Cannot start the browser. Check that Firefox is installed "
                      "(or set TRACKER_FIREFOX_BINARY / TRACKER_GECKODRIVER_PATH)")
        if not results:
            return EXIT_FATAL
    finally:
        if results:
            save_results(results, settings)

    if summary := summarize(results):
        log.info(summary)
    ok = sum(r.status is Status.OK for r in results)
    log.info("Done: %d ok, %d failed, %d not processed", ok, len(results) - ok, len(articles) - len(results))
    return EXIT_OK if ok == len(articles) else EXIT_PARTIAL


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = apply_overrides(get_settings(), args)
        setup_logging(settings.log_level, settings.log_file)
        articles = load_articles(get_marketplace(settings.marketplace), settings.input_file, args.articles)
    except Exception as exc:  # noqa: BLE001 - config / input problems: short message, no traceback
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FATAL

    if not articles:
        log.error("No articles to process")
        return EXIT_FATAL
    log.info("Processing %d article(s) on %s", len(articles), settings.marketplace)
    return run(settings, articles)
