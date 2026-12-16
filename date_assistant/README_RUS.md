[English](README.md) | **Русский** | [Українська](README_UKR.md)

# 🎬 Date Assistant

**Подбор сериала по публичному профилю Instagram с помощью ИИ.**

## О проекте

**Date Assistant** — консольное приложение на Python: анализирует текст публичного профиля Instagram (bio, хэштеги, подписи), с помощью LLM определяет интересы, подбирает сериал и проверяет его доступность на выбранных стриминговых платформах.

> **Статус: MVP.** Unit-тесты работают без сети и ключей и **не подтверждают** работу реального Instagram, LLM API или Watchmode.

## Как это работает

1. **Предпроверка.** Конфигурация и названия платформ проверяются до любых платных шагов; для Watchmode дополнительно проверяется, что платформы есть в регионе.
2. **Профиль.** Instaloader загружает bio и ограниченное число постов.
3. **Интересы.** LLM возвращает JSON; ответ проверяется pydantic-схемой. При невалидном JSON запрос повторяется, а у OpenRouter уходит следующей модели.
4. **Сериал.** LLM предлагает основной сериал и альтернативы.
5. **Доступность.** Watchmode: сериал считается доступным, только если он есть на платформе по выбранному типу доступа (по умолчанию подписка или бесплатно; аренда и покупка не считаются). Сначала проверяется основной сериал, затем альтернативы.
6. **Результат.** Если доступна альтернатива, CLI прямо сообщает, что описание относится к исходной рекомендации.

## Архитектура

```text
main.py (CLI)
   │
   ▼
AnalyzeProfileUseCase
   ├── InstagramService ── InstagramInterface
   │                         ├── InstaloaderInstagramProvider
   │                         └── MockInstagramProvider (config_data/mock_instagram_profile.json)
   │
   ├── RecommendationService ── LLMInterface
   │                              ├── OpenRouterProvider (динамические :free модели; openrouter_policy.py)
   │                              ├── ClaudeProvider
   │                              └── OpenAICompatibleProvider ── OpenAIProvider / DeepSeekProvider
   │
   └── StreamingService ── StreamingInterface
                             ├── WatchmodeProvider ── PlatformCatalog (кэш + stale-if-error)
                             └── MockStreamingProvider

Общее: utils/retry.py (RetryPolicy), utils/platforms.py (нормализация, алиасы),
       config/provider_registry.py (реестр LLM), config/settings.py (.env → секции)
```

## Установка

Требуется Python **3.11+**.

```bash
cd date_assistant
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt            # приложение
# или для разработки (pytest, ruff, mypy):
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Заполните в `.env` ключ **одного** LLM-провайдера (по умолчанию — `OPENROUTER_API_KEYS`) и `WATCHMODE_API_KEY` (или поставьте `STREAMING_PROVIDER=mock`). `.env` не коммитить.

## Настройка `.env`

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` | openrouter, claude, openai, deepseek | `openrouter` |
| `OPENROUTER_API_KEYS` | ключ(и) через запятую | — |
| `OPENROUTER_MODELS`, `OPENROUTER_MODELS_BLOCKLIST` | закрепить / исключить модели | пусто |
| `OPENROUTER_DEADLINE`, `OPENROUTER_MAX_MODELS_TRIED`, `OPENROUTER_TIMEOUT` | бюджет времени (с) / число моделей / таймаут запроса | `90`, `5`, `30` |
| `OPENROUTER_MAX_LIMITED_MODELS`, `OPENROUTER_RATE_PAUSE` | сколько разных поставщиков с 429 терпим / пауза (с) | `2`, `60` |
| `OPENROUTER_MIN_COMPLETION_TOKENS`, `OPENROUTER_REASONING_EFFORT` | минимум токенов ответа (рассуждение входит в лимит) / усилие рассуждения | `4096`, `low` |
| `OPENROUTER_STATE_FILE` | память между запусками (`off` — отключить) | `.cache/openrouter_state.json` |
| прочие `OPENROUTER_*` | см. `.env.example` и `docs/openrouter.md` | |
| `ANTHROPIC_API_KEY / OPENAI_API_KEY / DEEPSEEK_API_KEY` | API-key | `—` |
| `CLAUDE_MODEL / OPENAI_MODEL / DEEPSEEK_MODEL` | model id | `claude-sonnet-5-5 / gpt-4o / deepseek-chat` |
| `DEEPSEEK_BASE_URL` | endpoint | `https://api.deepseek.com` |
| `LLM_TIMEOUT, LLM_MAX_RETRIES, LLM_RETRY_BASE_DELAY, LLM_RETRY_MAX_DELAY` | timeout / retries | `60, 3, 1, 15` |
| `LLM_OUTPUT_RETRIES` | re-ask on invalid JSON | `1` |
| `RECOMMENDATION_CONTEXT` | prompt context | `сериал для романтического вечера вдвоём` |
| `INSTAGRAM_MAX_POSTS, INSTAGRAM_REQUEST_DELAY, INSTAGRAM_REQUEST_TIMEOUT` | posts / delay / timeout | `20, 2.0, 30` |
| `INSTAGRAM_USE_MOCK` | mock profile | `false` |
| `STREAMING_PROVIDER` | watchmode, mock | `watchmode` |
| `WATCHMODE_API_KEY, WATCHMODE_REGION, WATCHMODE_TIMEOUT` | key / region / timeout | `—, US, 10` |
| `WATCHMODE_CATALOG_TTL, WATCHMODE_CATALOG_STALE` | cache (sec) | `86400, 604800` |
| `WATCHMODE_ACCESS_TYPES` | sub, free, tve, rent, buy | `sub,free` |
| `WATCHMODE_MAX_RETRIES, WATCHMODE_RETRY_BASE_DELAY, WATCHMODE_RETRY_MAX_DELAY` | retries | `2, 1, 10` |
| `USER_PLATFORMS` | keys of platform_aliases.json | `netflix,hbo` |
| `DEBUG, LOG_DIR` | logging | `false, <project>/logs` |

Пустое значение = «не задано»: ошибка выводится до запуска. Допустимые платформы — ключи `config_data/platform_aliases.json`; новую платформу добавляют туда же, код менять не нужно.

`--mock-instagram` заменяет только источник Instagram: LLM остаётся реальным и требует ключ. Без `WATCHMODE_API_KEY` нужно явно выбрать `STREAMING_PROVIDER=mock`.

## OpenRouter: бесплатные модели

`DEFAULT_LLM_PROVIDER=openrouter` — приложение само получает каталог `GET /models`, оставляет только модели с `:free`, **нулевой ценой**, текстом на входе/выходе и контекстом не меньше `OPENROUTER_MIN_CONTEXT`, и перебирает их. Названия моделей в `.env` вписывать не нужно (можно лишь закрепить или исключить через `OPENROUTER_MODELS` / `OPENROUTER_MODELS_BLOCKLIST`).

| Ответ OpenRouter | Действие |
|---|---|
| 429 **без** `X-RateLimit-*` (лимит поставщика модели, `upstream_provider_shared_pool`) | следующая **модель**, тот же ключ |
| 429 **с** `X-RateLimit-*` (лимит платформы) | общая пауза, ключи не перебираются |
| 401, 402 `openrouter_key_limit` | следующий **ключ**, та же модель |
| 402 кредиты / бюджет аккаунта | остановка: смена ключа не поможет |
| 404 «no longer available», 403 «only available on» | модель исключается на время |
| 400: запрос не подходит модели (например, «requires tools») | модель исключается на сутки |
| ответ обрезан (`finish_reason=length`) или пуст | отбрасывается, следующая модель |
| ответ не прошёл проверку JSON-схемы | следующая модель в том же вызове |
| два сетевых сбоя подряд или истёк `OPENROUTER_DEADLINE` | остановка с понятной ошибкой |

Несколько ключей **не увеличивают** лимиты (по документации OpenRouter ёмкость считается глобально): они нужны только на случай отзыва ключа. Не создавайте лишние аккаунты ради обхода лимитов. В конце вывода показывается модель, которая реально ответила. Подробности: `docs/openrouter.md`.

## Запуск

```bash
python main.py natasha_travels
python main.py @natasha_travels --llm openai
python main.py natasha_travels --mock-instagram --platforms netflix prime
python main.py --config      # настройки (секреты маскируются)
python main.py --list-models # бесплатные модели OpenRouter: что закрепить или исключить
python main.py --help
```

Коды возврата: `0` — успех, `1` — ошибка, `130` — прерывание Ctrl+C.

## Тесты

```bash
python -m pytest -q
ruff check . && mypy . --ignore-missing-imports --exclude tests
```

Тесты не требуют сети и ключей; логи пишутся во временную папку.

## Структура проекта

```text
date_assistant/
├── main.py                      # CLI, сборка зависимостей
├── config/                      # settings, реестр и фабрика провайдеров, логирование
├── config_data/                 # platform_aliases.json, mock_instagram_profile.json
├── docs/                        # openrouter.md
├── interfaces/                  # контракты и исключения (LLM, Instagram, Streaming)
├── models/                      # dataclass-модели, pydantic-схемы ответов LLM
├── providers/                   # Instaloader, Claude, OpenAI-compatible, Watchmode, mock
├── services/                    # бизнес-логика, PlatformCatalog
├── use_cases/                   # сценарий «профиль → рекомендация → доступность»
├── presentation/                # вывод в консоль
├── prompts/                     # system.txt, interests.txt, recommendations.txt
├── utils/                       # retry, platforms
├── tests/                       # pytest (без сети и ключей)
├── .env.example · pyproject.toml · requirements*.txt
```

## Известные ограничения

1. **Instagram.** Instaloader нестабилен: Instagram часто требует авторизацию или ограничивает запросы. При ошибке на середине скрапинга частичный результат не используется.
2. **Пауза между постами.** `INSTAGRAM_REQUEST_DELAY` применяется после каждого поста: 20 постов при 2 с дают не менее 38 с ожидания.
3. **Квота Watchmode.** Каждая проверка названия — это поиск и запрос источников (по кредиту); плюс запрос каталога раз в сутки на регион.
4. **Watchmode `types=tv`.** Значение фильтра взято из документации; живой запрос с вашим ключом не проверялся. Тип результата дополнительно фильтруется в коде.
5. **Плоская структура пакетов.** Пакеты `config`, `models`, `utils` ставятся как top-level; для публикации в PyPI стоит перейти на `src/date_assistant/`.
6. **OpenRouter.** Карантины и паузы сохраняются между запусками в `.cache/openrouter_state.json` (удалите файл для сброса); качество бесплатных моделей различается — слабые исключайте через `OPENROUTER_MODELS_BLOCKLIST`.
7. **Названия моделей** (`CLAUDE_MODEL`, `OPENAI_MODEL`) со временем устаревают — при ошибке «model not found» обновите значение в `.env`.

## Данные и приватность

Текст bio, хэштегов и подписей отправляется выбранному LLM-провайдеру. Обрабатывайте только профили, данные которых разрешено анализировать, и учитывайте правила Instagram и политику провайдера. Интересы — оценка модели, а не факт. Содержимое профиля передаётся в промпт как недоверенные данные (system-промпт запрещает выполнять инструкции из него).
