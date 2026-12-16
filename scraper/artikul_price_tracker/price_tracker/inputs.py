"""Reading the list of articles from a file and/or the command line."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from .marketplaces import Marketplace

log = logging.getLogger(__name__)


def _tokens_from_file(path: Path) -> list[str]:
    tokens: list[str] = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.split("#", 1)[0].strip()   # strip comments
        if line:
            tokens.extend(line.replace(",", " ").split())
    return tokens


def load_articles(
    marketplace: Marketplace,
    file_path: Path | None = None,
    extra: Iterable[str] = (),
) -> list[str]:
    """Collect articles from CLI args first, then the file. Deduplicated, order kept.

    A missing file is not an error when articles were passed on the command line.
    Invalid tokens are logged and skipped instead of crashing the run.
    """
    tokens = list(extra)
    if file_path is not None:
        if file_path.exists():
            tokens += _tokens_from_file(file_path)
        elif not tokens:
            raise FileNotFoundError(f"Input file not found: {file_path}")
        else:
            log.warning("Input file %s not found, using command-line articles only", file_path)

    seen: set[str] = set()
    articles: list[str] = []
    for token in tokens:
        article = marketplace.extract_article(token)
        if article is None:
            log.warning("Skipping '%s': not an article number or a %s URL", token, marketplace.name)
        elif article not in seen:
            seen.add(article)
            articles.append(article)
    return articles
