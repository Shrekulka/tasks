# utils/platforms.py
"""
Единая точка работы с названиями стриминговых платформ.

Раньше нормализация ``strip().lower() + dedupe`` была скопирована в пяти
местах (main, Config.validate, StreamingService, WatchmodeProvider,
MockStreamingProvider, PlatformCatalog). Теперь она живёт здесь.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

ALIASES_PATH = Path(__file__).resolve().parent.parent / "config_data" / "platform_aliases.json"


def normalize_platforms(values: Iterable[object] | None) -> list[str]:
    """
    Привести список платформ к каноническому виду.

    - нестроковые и пустые значения отбрасываются;
    - регистр и пробелы нормализуются;
    - дубликаты удаляются с сохранением порядка.
    """
    if not values:
        return []
    return list(
        dict.fromkeys(
            item.strip().lower()
            for item in values
            if isinstance(item, str) and item.strip()
        )
    )


@lru_cache(maxsize=4)
def _read_aliases(path: Path) -> tuple[tuple[str, tuple[str, ...]], ...]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Не удалось загрузить алиасы платформ: {path}") from exc

    if not isinstance(data, dict) or not data:
        raise ValueError("platform_aliases.json должен содержать непустой JSON-объект")

    result = []
    for platform, names in data.items():
        if not isinstance(platform, str) or not isinstance(names, list):
            raise ValueError(f"Некорректная запись платформы в {path}: {platform!r}")
        if not all(isinstance(name, str) for name in names):
            raise ValueError(f"Алиасы платформы {platform!r} должны быть строками")
        result.append((platform.strip().lower(), tuple(names)))
    return tuple(result)


def load_platform_aliases(path: Path | None = None) -> dict[str, list[str]]:
    """
    Загрузить словарь ``платформа -> [названия источника в Watchmode]``.

    Файл читается один раз, но каждый вызов получает независимую копию.
    """
    return {platform: list(names) for platform, names in _read_aliases(path or ALIASES_PATH)}


def supported_platforms() -> list[str]:
    """Список платформ, известных приложению (ключи platform_aliases.json)."""
    return list(load_platform_aliases())
