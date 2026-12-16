"""Persisting results: a human-friendly Excel report and a machine-friendly CSV history."""

from __future__ import annotations

import csv
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import i18n
from .models import ProductSnapshot

log = logging.getLogger(__name__)

_NUMBER_FORMATS = {
    "money": "#,##0.00",
    "percent": '0.0"%"',
    "money_delta": "[Red]+#,##0.00;[Color10]-#,##0.00;0.00",
    "percent_delta": '[Red]+0.0"%";[Color10]-0.0"%";0.0"%"',
}
_MAX_COLUMN_WIDTH = 60

HISTORY_FIELDS = (
    "scraped_at", "marketplace", "article", "sku", "status", "name", "price", "old_price",
    "currency", "discount_percent", "in_stock", "seller", "url", "error",
)


def _build_workbook(snapshots: Sequence[ProductSnapshot], language: str) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Prices"
    ws.append(i18n.headers(language))
    for snapshot in snapshots:
        ws.append(i18n.row(snapshot, language))

    header_fill = PatternFill("solid", fgColor="DDEBF7")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"

    for idx, column in enumerate(i18n.COLUMNS, start=1):
        letter = get_column_letter(idx)
        fmt = _NUMBER_FORMATS.get(column.kind)
        longest = 0
        for cell in ws[letter]:
            longest = max(longest, len(str(cell.value)) if cell.value is not None else 0)
            if fmt and cell.row > 1:
                cell.number_format = fmt
        ws.column_dimensions[letter].width = min(max(longest + 2, 10), _MAX_COLUMN_WIDTH)
    return wb


def write_excel(snapshots: Sequence[ProductSnapshot], path: Path, language: str = "ru") -> Path:
    """Write the report atomically. If the target is locked (open in Excel), use a timestamped name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp_{path.name}")
    _build_workbook(snapshots, language).save(tmp)
    try:
        os.replace(tmp, path)
        return path
    except PermissionError:
        fallback = path.with_name(f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}")
        os.replace(tmp, fallback)
        log.warning("%s is locked (open in Excel?) - saved to %s instead", path, fallback)
        return fallback


def _migrate_history(path: Path) -> None:
    """Bring an existing history file to the current columns (older versions had fewer).

    Without this, new rows would be appended under an old header and every value after the
    inserted column would be shifted. A row that already has the CURRENT number of cells under
    an older, shorter header was written by a version that did not rewrite the header, so it
    is read with the current layout. The original file is kept as ``<name>.bak``.
    """
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    header, data = rows[0], rows[1:]
    if tuple(header) == HISTORY_FIELDS:
        return

    migrated = []
    for row in data:
        if not row:
            continue
        current_layout = len(row) == len(HISTORY_FIELDS) and len(header) != len(HISTORY_FIELDS)
        record = dict(zip(HISTORY_FIELDS if current_layout else header, row))
        migrated.append({name: record.get(name, "") for name in HISTORY_FIELDS})

    backup = path.with_name(path.name + ".bak")
    shutil.copy2(path, backup)
    tmp = path.with_name(f".tmp_{path.name}")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=HISTORY_FIELDS)
        writer.writeheader()
        writer.writerows(migrated)
    os.replace(tmp, path)
    log.warning("History file had an older column layout: migrated %d row(s), backup: %s",
                len(migrated), backup)


def load_last_prices(path: Path) -> dict[tuple[str, str], float]:
    """Last successfully read price per (marketplace, article); {} if there is no usable history.

    Never raises: a missing or damaged history just means "nothing to compare with".
    """
    if not path.exists() or path.stat().st_size == 0:
        return {}
    try:
        _migrate_history(path)                  # make sure the columns are what we expect
        prices: dict[tuple[str, str], float] = {}
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("status") == "ok" and row.get("price"):
                    try:
                        prices[(row["marketplace"], row["article"])] = float(row["price"])
                    except ValueError:
                        continue                # a damaged cell must not hide the other rows
        return prices                           # file order = time order, so the last row wins
    except Exception:  # noqa: BLE001
        log.exception("Could not read %s - price changes will not be shown", path)
        return {}


def append_history(snapshots: Sequence[ProductSnapshot], path: Path) -> Path:
    """Append-only CSV: this is what turns a scraper into a price *tracker*.

    Returns the file that was written (a side file if the original could not be migrated).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _migrate_history(path)
    except Exception:  # noqa: BLE001 - never lose new data because of an unreadable old file
        log.exception("Could not migrate %s - writing this run to a separate file", path)
        path = path.with_name(f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}")

    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=HISTORY_FIELDS, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        for snapshot in snapshots:
            writer.writerow(snapshot.to_record())
    return path
