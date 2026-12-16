# services/platform_catalog.py

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from config.logger_config import get_logger
from interfaces.streaming import StreamingError
from utils.platforms import normalize_platforms

logger = get_logger(__name__)


@dataclass
class _CatalogCache:
    source_ids: dict[str, frozenset[int]]
    expires_at: float
    stale_until: float


class PlatformCatalog:
    """
    Динамический каталог стриминговых платформ Watchmode.

    Не делает HTTP-запросов сам: функция fetch_sources передаётся извне,
    поэтому каталог тестируется без интернета.

    Одна платформа может соответствовать НЕСКОЛЬКИМ источникам Watchmode
    (например, «HBO Max» и «Max» как отдельные записи, или подписка и
    канал-дополнение). Раньше такая ситуация вызывала StreamingError
    «Неоднозначный ID платформы» и ломала весь каталог региона.
    Теперь платформа хранит множество ID.
    """

    def __init__(
        self,
        fetch_sources: Callable[[str], list[dict]],
        aliases: dict[str, list[str]],
        ttl_seconds: float = 86400,
        stale_if_error_seconds: float = 604800,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds должен быть больше нуля")
        if stale_if_error_seconds < 0:
            raise ValueError("stale_if_error_seconds не может быть отрицательным")
        if not isinstance(aliases, dict) or not aliases:
            raise ValueError("Необходимо передать непустой словарь алиасов")

        self._fetch_sources = fetch_sources
        self._ttl_seconds = ttl_seconds
        self._stale_if_error_seconds = stale_if_error_seconds
        self._clock = clock
        self._cache: dict[str, _CatalogCache] = {}
        self._alias_lookup = self._build_alias_lookup(aliases)

    @classmethod
    def _build_alias_lookup(cls, aliases: dict[str, list[str]]) -> dict[str, str]:
        lookup: dict[str, str] = {}

        for platform, names in aliases.items():
            normalized_platform = platform.strip().lower()
            if not normalized_platform:
                raise ValueError("Название платформы не может быть пустым")
            if not isinstance(names, list):
                raise ValueError(f"Алиасы {platform} должны быть списком")

            for name in [platform, *names]:
                normalized_name = cls._normalize(name)
                if not normalized_name:
                    continue
                previous = lookup.get(normalized_name)
                if previous is not None and previous != normalized_platform:
                    raise ValueError(f"Конфликт алиаса: {name} (платформы {previous} и {normalized_platform})")
                lookup[normalized_name] = normalized_platform

        return lookup

    @staticmethod
    def _normalize(value: str) -> str:
        """«Disney+» → «disney», «HBO Max» → «hbomax»: сравнение без регистра и пунктуации."""
        return re.sub(r"[^a-z0-9]+", "", value.casefold())

    def _build_source_ids(self, sources: list[dict]) -> dict[str, frozenset[int]]:
        if not isinstance(sources, list):
            raise StreamingError("Каталог Watchmode должен быть списком", error_type="server")

        collected: dict[str, set[int]] = {}

        for source in sources:
            if not isinstance(source, dict):
                continue

            name = source.get("name") or source.get("source_name") or ""
            if not isinstance(name, str) or not name:
                continue

            platform = self._alias_lookup.get(self._normalize(name))
            if platform is None:
                continue

            try:
                source_id = int(source.get("id") or source.get("source_id") or 0)
            except (TypeError, ValueError):
                continue

            if source_id > 0:
                collected.setdefault(platform, set()).add(source_id)

        return {platform: frozenset(ids) for platform, ids in collected.items()}

    def get_source_ids(self, region: str, force_refresh: bool = False) -> dict[str, frozenset[int]]:
        region = region.strip().upper()
        if not region:
            raise ValueError("Регион не может быть пустым")

        now = self._clock()
        cached = self._cache.get(region)

        if cached is not None and now < cached.expires_at and not force_refresh:
            return dict(cached.source_ids)

        try:
            source_ids = self._build_source_ids(self._fetch_sources(region))

            if not source_ids:
                raise StreamingError(
                    f"Не удалось сопоставить ни одну платформу для региона {region}",
                    error_type="platform_unresolved",
                )

            expires_at = now + self._ttl_seconds
            self._cache[region] = _CatalogCache(
                source_ids=source_ids,
                expires_at=expires_at,
                stale_until=expires_at + self._stale_if_error_seconds,
            )
            logger.info("Каталог платформ обновлён: region=%s, платформ=%d", region, len(source_ids))
            return dict(source_ids)

        except StreamingError as exc:
            # Временный сбой + кэш не старше stale_until → работаем по устаревшему каталогу.
            if exc.retryable and cached is not None and now < cached.stale_until:
                logger.warning("Временный сбой Watchmode (%s). Используем кэш каталога для %s", exc, region)
                return dict(cached.source_ids)
            raise

    def resolve(self, platforms: list[str], region: str) -> dict[str, frozenset[int]]:
        """
        Сопоставить платформы с ID источников региона.

        Платформы, которых нет в регионе, пропускаются с предупреждением —
        сериал всё равно можно проверить на остальных. Ошибка возникает,
        только если не найдено ни одной.
        """
        requested = normalize_platforms(platforms)
        if not requested:
            raise ValueError("Необходимо указать платформы")

        source_ids = self.get_source_ids(region)
        resolved = {platform: source_ids[platform] for platform in requested if platform in source_ids}
        missing = [platform for platform in requested if platform not in resolved]

        if not resolved:
            raise StreamingError(
                f"Ни одна из платформ ({', '.join(requested)}) не найдена в регионе {region.upper()}",
                error_type="platform_unresolved",
            )

        if missing:
            logger.warning(
                "Платформы недоступны в регионе %s и будут пропущены: %s", region.upper(), ", ".join(missing)
            )

        return resolved

    def invalidate(self, region: str | None = None) -> None:
        """Принудительно сбросить кэш."""
        if region is None:
            self._cache.clear()
        else:
            self._cache.pop(region.strip().upper(), None)
