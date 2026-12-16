# providers/watchmode_provider.py

import re
from collections.abc import Iterable

import httpx

from config.logger_config import get_logger
from interfaces.streaming import StreamingError, StreamingInterface
from models.recommendation import AvailabilityStatus, StreamingAvailability
from services.platform_catalog import PlatformCatalog
from utils.platforms import normalize_platforms
from utils.retry import RetryPolicy, retry_call

logger = get_logger(__name__)

_BASE_URL = "https://api.watchmode.com/v1"
_SERIES_TYPES = frozenset({"tv_series", "tv_miniseries"})
_LEADING_ARTICLES = frozenset({"the", "a", "an"})


class WatchmodeProvider(StreamingInterface):
    """
    Провайдер доступности сериалов на базе Watchmode API.

    Особенности:
    - ключ передаётся в заголовке X-API-Key (рекомендовано документацией);
    - временные сбои (таймаут, 429, 5xx) повторяются по RetryPolicy
      и помечаются retryable — тогда PlatformCatalog может отдать кэш;
    - «доступно» означает только выбранные типы доступа (по умолчанию
      подписка и бесплатный просмотр): сериал, который можно лишь купить
      или арендовать на Prime Video, НЕ считается доступным на «prime»;
    - название ищется терпимо: без артиклей, год ±YEAR_TOLERANCE.
    """

    YEAR_TOLERANCE = 1

    def __init__(
        self,
        api_key: str,
        region: str,
        timeout: float,
        platform_aliases: dict[str, list[str]],
        catalog_ttl_seconds: float = 86400,
        catalog_stale_seconds: float = 604800,
        access_types: Iterable[str] = ("sub", "free"),
        retry: RetryPolicy | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise StreamingError("WATCHMODE_API_KEY не задан", error_type="auth")
        if not region or not re.fullmatch(r"[A-Za-z]{2}", region):
            raise ValueError("Регион должен состоять из двух букв, например US или UA")
        if timeout <= 0:
            raise ValueError("Timeout должен быть больше нуля")

        self._access_types = frozenset(normalize_platforms(access_types))
        if not self._access_types:
            raise ValueError("access_types не может быть пустым")

        self._region = region.upper()
        self._retry = retry or RetryPolicy(max_attempts=2)

        self._owns_client = client is None
        if client is None:
            self._client = httpx.Client(timeout=httpx.Timeout(timeout), headers={"X-API-Key": api_key})
        else:
            self._client = client
            self._client.headers.setdefault("X-API-Key", api_key)

        self._platform_catalog = PlatformCatalog(
            fetch_sources=self._fetch_platform_sources,
            aliases=platform_aliases,
            ttl_seconds=catalog_ttl_seconds,
            stale_if_error_seconds=catalog_stale_seconds,
        )

    # ── HTTP ────────────────────────────────────────────────────────────

    def _request_once(self, endpoint: str, params: dict | None) -> dict | list:
        url = f"{_BASE_URL}/{endpoint.lstrip('/')}"

        try:
            response = self._client.get(url, params=params)
            response.raise_for_status()
            return response.json()

        except httpx.TimeoutException as exc:
            raise StreamingError("Превышено время ожидания Watchmode", "timeout", retryable=True) from exc

        except httpx.HTTPStatusError as exc:
            raise self._status_error(exc) from exc

        except httpx.RequestError as exc:
            raise StreamingError(f"Ошибка соединения с Watchmode: {exc}", "connection", retryable=True) from exc

        except ValueError as exc:
            raise StreamingError("Watchmode вернул некорректный JSON", "server") from exc

    @staticmethod
    def _status_error(exc: httpx.HTTPStatusError) -> StreamingError:
        status = exc.response.status_code

        if status in (401, 403):
            return StreamingError("Ошибка авторизации Watchmode: проверьте WATCHMODE_API_KEY", "auth")

        if status == 429:
            try:
                retry_after: float | None = float(exc.response.headers.get("Retry-After", ""))
            except ValueError:
                retry_after = None
            return StreamingError(
                "Превышен лимит запросов или месячная квота Watchmode", "quota", retryable=True, retry_after=retry_after
            )

        if status == 408 or status >= 500:
            return StreamingError(f"Watchmode временно недоступен (HTTP {status})", "server", retryable=True)

        return StreamingError(f"Watchmode HTTP {status}", "unknown")

    def _request_json(self, endpoint: str, params: dict | None = None) -> dict | list:
        return retry_call(
            lambda: self._request_once(endpoint, params),
            retryable=lambda exc: isinstance(exc, StreamingError) and exc.retryable,
            policy=self._retry,
        )

    def _fetch_platform_sources(self, region: str) -> list[dict]:
        data = self._request_json("/sources/", params={"regions": region})
        if not isinstance(data, list):
            raise StreamingError("Некорректный каталог источников Watchmode", "server")
        return data

    # ── Публичный API ───────────────────────────────────────────────────

    def preflight(self, platforms: list[str]) -> None:
        """Проверить, что выбранные платформы существуют в регионе (до скрапинга и LLM)."""
        self._platform_catalog.resolve(normalize_platforms(platforms), self._region)

    def find_show(self, title: str, platforms: list[str], year: int | None = None) -> StreamingAvailability:
        if not title or not title.strip():
            raise ValueError("Название сериала не может быть пустым")

        requested = normalize_platforms(platforms)
        if not requested:
            raise ValueError("Не указаны стриминговые платформы")

        # Сначала конфигурация платформ — до запросов по конкретному сериалу.
        platform_ids = self._platform_catalog.resolve(requested, self._region)

        logger.info("Watchmode: title=%s, year=%s, region=%s", title, year, self._region)

        watchmode_id = self._search_title(title=title, year=year)
        if watchmode_id is None:
            return StreamingAvailability(
                title=title,
                status=AvailabilityStatus.UNKNOWN,
                requested_platforms=requested,
                error_message="Не найдено однозначное совпадение сериала в каталоге Watchmode",
            )

        available_sources = self._extract_available_sources(self._get_sources(watchmode_id))

        available_on: dict[str, str] = {}
        for platform, source_ids in platform_ids.items():
            matched = sorted(source_ids & available_sources.keys())
            if matched:
                available_on[platform] = next((available_sources[i] for i in matched if available_sources[i]), "")

        not_available_on = [platform for platform in requested if platform not in available_on]

        return StreamingAvailability(
            title=title,
            status=AvailabilityStatus.AVAILABLE if available_on else AvailabilityStatus.NOT_AVAILABLE,
            available_on=available_on,
            not_available_on=not_available_on,
            requested_platforms=requested,
            checked_platforms=list(platform_ids),
        )

    # ── Поиск и разбор ответов ──────────────────────────────────────────

    @staticmethod
    def _normalize_title(title: str) -> str:
        """«The Bear» и «Bear» считаются одним названием; регистр и пунктуация не важны."""
        words = re.findall(r"\w+", title.casefold())
        if len(words) > 1 and words[0] in _LEADING_ARTICLES:
            words = words[1:]
        return " ".join(words)

    @staticmethod
    def _year_distance(item: dict, year: int) -> int | None:
        try:
            return abs(int(item.get("year")) - year)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None

    def _pick_series(self, results: list, title: str, year: int | None) -> dict | None:
        """
        Выбрать единственное однозначное совпадение или вернуть None.

        Случайный результат не берём: лучше «неизвестно», чем чужой сериал.
        """
        expected = self._normalize_title(title)
        candidates = [
            item
            for item in results
            if isinstance(item, dict)
            and item.get("type") in _SERIES_TYPES
            and self._normalize_title(item.get("name") or "") == expected
        ]

        if year is not None and candidates:
            scored = [(self._year_distance(item, year), item) for item in candidates]
            known = [(dist, item) for dist, item in scored if dist is not None]
            if known:
                best = min(dist for dist, _ in known)
                if best > self.YEAR_TOLERANCE:
                    candidates = []
                else:
                    candidates = [item for dist, item in known if dist == best]
            # если у кандидатов год неизвестен — полагаемся на уникальность названия

        if len(candidates) != 1:
            logger.warning(
                "Не удалось однозначно определить сериал: title=%s, year=%s, matches=%d",
                title, year, len(candidates),
            )
            return None

        return candidates[0]

    def _search_title(self, title: str, year: int | None = None) -> int | None:
        data = self._request_json(
            "/search/",
            # По документации Watchmode значения фильтра: tv, movie, person.
            # Точный тип проверяется ещё раз на нашей стороне (_SERIES_TYPES).
            params={"search_field": "name", "search_value": title, "types": "tv"},
        )

        if not isinstance(data, dict):
            raise StreamingError("Некорректный ответ поиска Watchmode", "server")

        results = data.get("title_results")
        if not isinstance(results, list):
            raise StreamingError("Watchmode не вернул список сериалов", "server")

        match = self._pick_series(results, title, year)
        if match is None:
            return None

        try:
            return int(match["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise StreamingError("Watchmode вернул некорректный ID сериала", "server") from exc

    def _get_sources(self, watchmode_id: int) -> list[dict]:
        data = self._request_json(f"/title/{watchmode_id}/sources/", params={"regions": self._region})
        if not isinstance(data, list):
            raise StreamingError("Watchmode вернул неправильную структуру источников", "server")
        return [item for item in data if isinstance(item, dict)]

    def _extract_available_sources(self, sources: list[dict]) -> dict[int, str]:
        """source_id → URL, только для разрешённых типов доступа (sub/free/…)."""
        result: dict[int, str] = {}

        for source in sources:
            access_type = str(source.get("type") or "").strip().lower()
            if access_type not in self._access_types:
                continue

            try:
                source_id = int(source.get("source_id") or source.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if source_id <= 0:
                continue

            url = source.get("web_url") or ""
            if not result.get(source_id):
                result[source_id] = url

        return result

    # ── Ресурсы ─────────────────────────────────────────────────────────

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "WatchmodeProvider":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


class MockStreamingProvider(StreamingInterface):
    """
    Тестовый провайдер стриминга по словарю известных тайтлов.

    Честный mock: возвращает все три статуса, поэтому проверяются все
    ветви кода, включая «сериал не на платформах».

    UNKNOWN       — название отсутствует в словаре;
    AVAILABLE     — найден хотя бы на одной выбранной платформе;
    NOT_AVAILABLE — известен, но не на выбранных платформах.
    """

    _KNOWN: dict[str, dict[str, str]] = {
        "succession": {"hbo": "https://www.max.com/shows/succession"},
        "the bear": {"netflix": "https://www.netflix.com/title/81391186"},
        "the white lotus": {"hbo": "https://www.max.com/shows/the-white-lotus"},
        "fleabag": {"prime": "https://www.primevideo.com/detail/Fleabag"},
        "ozark": {"netflix": "https://www.netflix.com/title/80117552"},
        "euphoria": {"hbo": "https://www.max.com/shows/euphoria"},
        "the crown": {"netflix": "https://www.netflix.com/title/80025678"},
        "squid game": {"netflix": "https://www.netflix.com/title/81040344"},
        "house of the dragon": {"hbo": "https://www.max.com/shows/house-of-the-dragon"},
        "severance": {"apple": "https://tv.apple.com/us/show/severance"},
    }

    def find_show(self, title: str, platforms: list[str], year: int | None = None) -> StreamingAvailability:
        requested = normalize_platforms(platforms)
        if not requested:
            raise ValueError("Необходимо указать хотя бы одну платформу")

        logger.info("[MOCK] Ищем '%s' на %s", title, ", ".join(requested))

        # Та же нормализация, что и у реального провайдера: «White Lotus» = «The White Lotus».
        key = WatchmodeProvider._normalize_title(title)
        known = {WatchmodeProvider._normalize_title(name): urls for name, urls in self._KNOWN.items()}.get(key)

        if known is None:
            return StreamingAvailability(
                title=title,
                status=AvailabilityStatus.UNKNOWN,
                requested_platforms=requested,
                error_message="Название отсутствует в тестовом каталоге MOCK",
            )

        available_on = {platform: url for platform, url in known.items() if platform in requested}

        return StreamingAvailability(
            title=title,
            status=AvailabilityStatus.AVAILABLE if available_on else AvailabilityStatus.NOT_AVAILABLE,
            available_on=available_on,
            not_available_on=[platform for platform in requested if platform not in available_on],
            requested_platforms=requested,
            checked_platforms=requested.copy(),
        )
