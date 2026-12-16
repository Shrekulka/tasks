# Artikul Price Tracker

**English** · [Русский](README_RUS.md) · [Українська](README_UKR.md)

Selenium + Firefox price tracker for online marketplaces. It supports Foxtrot (the default) and Rozetka, both reachable from Ukraine without a VPN. Give it article numbers or product URLs; it opens each product page and records the name, price, price before discount, discount percent, stock status and seller. Every run produces an Excel report and appends to a CSV history, so you can follow price changes over time.

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [Usage](#usage)
- [Supported marketplaces](#supported-marketplaces)
- [Output](#output)
- [Configuration](#configuration)
- [Security check](#security-check)
- [Troubleshooting](#troubleshooting)
- [Adding a marketplace](#adding-a-marketplace)
- [Tests](#tests)
- [Project structure](#project-structure)
- [Limitations](#limitations)

## What it does

| Feature | How it works |
| --- | --- |
| Fault tolerance | Per-article retries with exponential backoff, browser restart only after a real browser crash, one bad article never stops the batch, partial results are saved on `Ctrl+C` |
| Ban protection | Random pauses between articles, anti-bot page detection, automatic stop after N blocked or unreachable results in a row, optional proxy |
| No hard-coded data | Paths, timeouts, proxy, language and marketplace come from `.env` or CLI flags |
| DRY and extensible | A marketplace is one `Marketplace` object (URL template, CSS selectors with fallbacks, markers); adding a site does not touch the scraper |
| Price changes | Every run is compared with the last successful price in the history: a log line for each change, a summary, and `Previous price`, `Change` and `Change, %` columns in Excel (a drop is green, a rise is red) |
| No driver setup | Selenium Manager finds or downloads `geckodriver`; no platform binary in the repository |
| Testable | HTML parsing is separate from the browser; the test suite runs without Firefox |

## Quick start

Requirements: Python 3.10+ and Firefox.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # optional
python -m price_tracker
```

Without arguments the tracker reads `articles.txt` (one article or URL per line, `#` starts a comment).

## Usage

```bash
python -m price_tracker                                      # articles.txt
python -m price_tracker https://www.foxtrot.com.ua/uk/shop/televizoriy-lg-50nu900b6la.html
python -m price_tracker -m rozetka 591504403 https://rozetka.com.ua/617886791/p617886791/
python -m price_tracker -f my_list.txt -l en --no-headless -o reports/today.xlsx
python -m price_tracker --help
```

| Flag | Meaning |
| --- | --- |
| `-f`, `--file` | input file (default `TRACKER_INPUT_FILE`) |
| `-o`, `--output` | Excel report path |
| `-m`, `--marketplace` | marketplace name |
| `-l`, `--language` | report language: `ru`, `en`, `uk` |
| `--no-headless` | show the browser window |
| `--no-history` | do not append to the CSV history |
| `--save-html` | save the HTML of every fetched page to `reports/debug/` (to find selectors) |
| `--log-level` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

Exit codes: `0` all articles succeeded, `1` some failed, `2` nothing could be processed (bad config, no articles, browser did not start).

## Supported marketplaces

| Name (`-m`) | Site | Reachable from Ukraine | Article |
| --- | --- | --- | --- |
| `foxtrot` (default) | foxtrot.com.ua | yes, no VPN needed | the product URL (`.../shop/<name>.html`) or just its `<name>` part; the numeric "Код" is read from the page |
| `rozetka` | rozetka.com.ua | yes, no VPN needed | the "Код" on the product page = the number after `p` in the URL (`.../p591504403/`) |
| `wildberries` | wildberries.ru | no, needs a VPN or `TRACKER_PROXY` | the number in `/catalog/<article>/` |

Foxtrot product URLs contain a name, not the numeric code, so list product URLs (a bare code such as `7269842` cannot be turned into a URL and is skipped with a warning). The numeric code is read from the page into the `Product code` column. Use links to single products: a model or category page such as `.../mobilnye_telefony_apple-iphone-18-pro.html` has no price of its own and ends with an error that says so; open one variant (memory, colour) and use its link.

Data is taken from the structured product data embedded in the page (schema.org JSON-LD) first, then from CSS selectors, then from meta tags. The old price is read from the page markup, so it is empty when no discount is shown.

## Output

`reports/prices_report.xlsx` is rewritten on every run (prices are real numbers; headers follow the report language). If the file is open in Excel, the report is saved next to it with a timestamp instead.

Price changes are shown for products that already have a successful run in the history: the log prints `PRICE DOWN` or `PRICE UP` with the old and new price, followed by the summary `Price changes: N down, N up, N unchanged, N new`. A product seen for the first time has empty change cells. With `--no-history` there is nothing to compare with.

`reports/prices_history.csv` is append-only and language-independent: `scraped_at, marketplace, article, sku, status, name, price, old_price, currency, discount_percent, in_stock, seller, url, error`. If an older history file has fewer columns, it is migrated automatically (a `.bak` copy is kept).

| Status | Meaning |
| --- | --- |
| `ok` | page parsed; `in_stock` is `false` for a sold-out item, empty if unknown |
| `not_found` | the marketplace says the product does not exist |
| `blocked` | anti-bot or captcha page |
| `unreachable` | the site cannot be reached (DNS, connection, proxy) |
| `error` | timeout, browser error or unknown page layout |

## Configuration

Environment variables with the `TRACKER_` prefix, usually in `.env` (see `.env.example`). CLI flags override `.env`; `.env` overrides defaults.

| Variable | Default | Meaning |
| --- | --- | --- |
| `MARKETPLACE` | `foxtrot` | which `Marketplace` description to use |
| `INPUT_FILE` | `articles.txt` | list of articles or URLs |
| `OUTPUT_FILE` | `reports/prices_report.xlsx` | Excel report |
| `HISTORY_FILE` | `reports/prices_history.csv` | CSV history (empty value disables it) |
| `REPORT_LANGUAGE` | `ru` | `ru`, `en` or `uk` |
| `HEADLESS` | `true` | run Firefox without a window |
| `PROXY` | empty | `host:port` or `scheme://host:port` |
| `GECKODRIVER_PATH`, `FIREFOX_BINARY` | empty | only if auto-detection fails |
| `USER_AGENT` | empty | empty means Firefox's real User-Agent |
| `PAGE_LOAD_TIMEOUT` / `ELEMENT_TIMEOUT` / `DATA_TIMEOUT` | `30` / `15` / `5` | seconds |
| `MAX_RETRIES` / `RETRY_BACKOFF` | `3` / `2.0` | attempts per article; base delay, doubled each time |
| `MIN_PAUSE` / `MAX_PAUSE` | `4.0` / `8.0` | random pause between articles, seconds |
| `ABORT_AFTER_BLOCKS` | `3` | stop after this many `blocked` or `unreachable` results in a row |
| `CHALLENGE_WAIT` | `120` | visible browser only: seconds to wait for you to pass a security check |
| `PROFILE_DIR` | empty | keep Firefox cookies between runs (for example `.browser_profile`) |
| `DRIVER_START_ATTEMPTS` | `2` | attempts to start Firefox |
| `LOG_LEVEL` / `LOG_FILE` | `INFO` / empty | logging |
| `DEBUG_DIR` | `reports/debug` | where the page HTML is saved on a parse failure (empty disables it) |
| `SAVE_HTML` | `false` | save the HTML of every fetched page to `DEBUG_DIR` |

## Security check

Marketplaces may protect their pages with an automatic bot check (Rozetka does): a "verifying you are human" page with a checkbox. The tracker does not solve or bypass it: a person passes it.

1. Run with a visible window: `python -m price_tracker --no-headless`.
2. When the log says `Security check detected`, tick the checkbox in the Firefox window. The tracker waits up to `TRACKER_CHALLENGE_WAIT` seconds (120 by default) and then continues by itself.
3. Optional: set `TRACKER_PROFILE_DIR=.browser_profile`. Firefox then keeps its cookies between runs, so the check is shown less often.

Headless mode cannot pass the check. Short pauses and frequent runs make the check appear more often, so keep `MIN_PAUSE` / `MAX_PAUSE` generous and run the tracker only as often as you need.

## Troubleshooting

| Symptom | Cause | What to do |
| --- | --- | --- |
| `site unreachable (connectionFailure)` | Firefox cannot reach the site: no internet, DNS problem or a regional block of `wildberries.ru` | Open the product URL in a normal Firefox window. If it does not load there either, use a VPN or set `TRACKER_PROXY` |
| `no product data found: this may be a category or model page` | the link opens a category or a model page (for example all iPhone 18 Pro variants), which has no price of its own | open one specific product (memory, colour) and use its link |
| `Skipping '7269842': not an article number or a foxtrot URL` | Foxtrot product URLs contain a name, not the numeric code | put the full product URL (or its name part) in `articles.txt` |
| `security-check page detected` / `anti-bot page detected` | the marketplace shows its "verifying you are human" page | run with `--no-headless` and pass the check by hand, see [Security check](#security-check); use longer pauses |
| `product page did not render` | wrong article, or the page layout changed | open the URL manually; if the product exists, update the selectors |
| `selectors may be outdated` | the page loaded but no price or stock info was found | open the saved `reports/debug/<marketplace>_<article>.html`, find the price element and add its selector to `price_tracker/marketplaces.py` |
| `Cannot start the browser` | Firefox is not installed or not found | install Firefox or set `TRACKER_FIREFOX_BINARY` |
| report saved as `prices_report_YYYYMMDD_HHMMSS.xlsx` | the original file is open in Excel | close it before the next run |

## Adding a marketplace

Add one object to `price_tracker/marketplaces.py` and register it. The selectors below are an illustration; verify them on the live site.

```python
EXAMPLE_SHOP = Marketplace(
    name="example-shop",
    url_template="https://shop.example.ua/product/{article}/",
    article_pattern=r"/product/(\d+)",
    ready_selectors=("h1",),
    data_selectors=(".price",),
    selectors={"name": ("h1",), "price": (".price",), "old_price": (".price-old",)},
    currency="UAH",
)
MARKETPLACES = {m.name: m for m in (FOXTROT, ROZETKA, WILDBERRIES, EXAMPLE_SHOP)}
```

Run it with `-m example-shop`. Each field takes a tuple of CSS selectors; the first one that matches wins.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use saved HTML fixtures and a fake driver, so they need neither Firefox nor network access.

## Project structure

<details>
<summary>Show the files</summary>

```text
artikul_price_tracker/
├── price_tracker/
│   ├── __main__.py        # python -m price_tracker
│   ├── cli.py             # arguments, orchestration, exit codes
│   ├── config.py          # Settings (pydantic-settings, .env, TRACKER_* variables)
│   ├── driver.py          # Firefox options and driver factory, proxy
│   ├── scraper.py         # PriceScraper: waits, retries, recovery, block detection
│   ├── parser.py          # HTML -> ProductSnapshot (pure functions)
│   ├── marketplaces.py    # marketplace descriptions
│   ├── inputs.py          # articles.txt / CLI -> clean article list
│   ├── changes.py         # price changes between runs
│   ├── storage.py         # Excel report and CSV history
│   ├── models.py          # ProductSnapshot, Status
│   ├── i18n.py            # report labels (ru / en / uk)
│   └── logging_setup.py   # console and rotating file logs
├── tests/                 # pytest, no browser needed
├── articles.txt
├── .env.example
├── requirements.txt
└── requirements-dev.txt
```

</details>

## Limitations

- Marketplaces change their HTML and run anti-bot protection. A layout change is fixed in `marketplaces.py` only.
- `wildberries.ru` is not reachable from Ukraine without a VPN or proxy; use `foxtrot` or `rozetka` instead.
- Foxtrot: name, price, currency, seller, stock status and product code come from the page's structured data; the old price comes from the page markup. A sold-out Foxtrot page has not been tested yet: if one is reported wrongly, run `--save-html` on it and send the file.
- Follow the site's terms of use: keep reasonable pauses and collect only what you need.
