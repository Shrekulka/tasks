[English](README.md) | [Русский](README_RUS.md) | **Українська**

# 🎬 Date Assistant

**Добір серіалу за публічним профілем Instagram за допомогою ШІ.**

## Про проєкт

**Date Assistant** — консольний застосунок на Python: аналізує текст публічного профілю Instagram (bio, хештеги, підписи), за допомогою LLM визначає інтереси, добирає серіал і перевіряє його доступність на вибраних стримінгових платформах.

> **Статус: MVP.** Unit-тести працюють без мережі та ключів і **не підтверджують** роботу реального Instagram, LLM API чи Watchmode.

## Як це працює

1. **Попередня перевірка.** Конфігурація й назви платформ перевіряються до будь-яких платних кроків; для Watchmode додатково перевіряється, що платформи є в регіоні.
2. **Профіль.** Instaloader завантажує bio та обмежену кількість постів.
3. **Інтереси.** LLM повертає JSON; відповідь перевіряється pydantic-схемою. За невалідного JSON запит повторюється, а в OpenRouter іде наступній моделі.
4. **Серіал.** LLM пропонує основний серіал і альтернативи.
5. **Доступність.** Watchmode: серіал вважається доступним, лише якщо він є на платформі за вибраним типом доступу (за замовчуванням підписка або безкоштовно; оренда й купівля не враховуються). Спочатку перевіряється основний серіал, потім альтернативи.
6. **Результат.** Якщо доступна альтернатива, CLI прямо повідомляє, що опис стосується початкової рекомендації.

## Архітектура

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

## Встановлення

Потрібен Python **3.11+**.

```bash
cd date_assistant
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt            # застосунок
# або для розробки (pytest, ruff, mypy):
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Заповніть у `.env` ключ **одного** LLM-провайдера (за замовчуванням — `OPENROUTER_API_KEYS`) та `WATCHMODE_API_KEY` (або встановіть `STREAMING_PROVIDER=mock`). `.env` не комітити.

## Налаштування `.env`

| Змінна | Призначення | За замовчуванням |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` | openrouter, claude, openai, deepseek | `openrouter` |
| `OPENROUTER_API_KEYS` | ключ(і) через кому | — |
| `OPENROUTER_MODELS`, `OPENROUTER_MODELS_BLOCKLIST` | закріпити / виключити моделі | порожньо |
| `OPENROUTER_DEADLINE`, `OPENROUTER_MAX_MODELS_TRIED`, `OPENROUTER_TIMEOUT` | бюджет часу (с) / кількість моделей / таймаут запиту | `90`, `5`, `30` |
| `OPENROUTER_MAX_LIMITED_MODELS`, `OPENROUTER_RATE_PAUSE` | скільки різних постачальників із 429 терпимо / пауза (с) | `2`, `60` |
| `OPENROUTER_MIN_COMPLETION_TOKENS`, `OPENROUTER_REASONING_EFFORT` | мінімум токенів відповіді (міркування входить у ліміт) / зусилля міркування | `4096`, `low` |
| `OPENROUTER_STATE_FILE` | пам'ять між запусками (`off` — вимкнути) | `.cache/openrouter_state.json` |
| інші `OPENROUTER_*` | див. `.env.example` і `docs/openrouter.md` | |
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

Порожнє значення = «не задано»: помилку буде показано до запуску. Допустимі платформи — ключі `config_data/platform_aliases.json`; нову платформу додають туди ж, код змінювати не треба.

`--mock-instagram` замінює лише джерело Instagram: LLM залишається справжнім і потребує ключ. Без `WATCHMODE_API_KEY` потрібно явно вибрати `STREAMING_PROVIDER=mock`.

## OpenRouter: безкоштовні моделі

`DEFAULT_LLM_PROVIDER=openrouter` — застосунок сам отримує каталог `GET /models`, лишає тільки моделі з `:free`, **нульовою ціною**, текстом на вході/виході та контекстом не меншим за `OPENROUTER_MIN_CONTEXT`, і перебирає їх. Назви моделей у `.env` вписувати не потрібно (можна лише закріпити чи виключити через `OPENROUTER_MODELS` / `OPENROUTER_MODELS_BLOCKLIST`).

| Відповідь OpenRouter | Дія |
|---|---|
| 429 **без** `X-RateLimit-*` (ліміт постачальника моделі, `upstream_provider_shared_pool`) | наступна **модель**, той самий ключ |
| 429 **з** `X-RateLimit-*` (ліміт платформи) | спільна пауза, ключі не перебираються |
| 401, 402 `openrouter_key_limit` | наступний **ключ**, та сама модель |
| 402 кредити / бюджет акаунта | зупинка: заміна ключа не допоможе |
| 404 «no longer available», 403 «only available on» | модель тимчасово виключається |
| 400: запит не підходить моделі (наприклад, «requires tools») | модель виключається на добу |
| відповідь обрізана (`finish_reason=length`) або порожня | відкидається, наступна модель |
| відповідь не пройшла перевірку JSON-схеми | наступна модель у тому самому виклику |
| два мережеві збої поспіль або вичерпано `OPENROUTER_DEADLINE` | зупинка з зрозумілою помилкою |

Кілька ключів **не збільшують** ліміти (за документацією OpenRouter ємність рахується глобально): вони потрібні лише на випадок відкликання ключа. Не створюйте зайві акаунти для обходу лімітів. Наприкінці виводу показано модель, яка справді відповіла. Деталі: `docs/openrouter.md`.

## Запуск

```bash
python main.py natasha_travels
python main.py @natasha_travels --llm openai
python main.py natasha_travels --mock-instagram --platforms netflix prime
python main.py --config      # налаштування (секрети маскуються)
python main.py --list-models # безкоштовні моделі OpenRouter: що закріпити чи виключити
python main.py --help
```

Коди повернення: `0` — успіх, `1` — помилка, `130` — переривання Ctrl+C.

## Тести

```bash
python -m pytest -q
ruff check . && mypy . --ignore-missing-imports --exclude tests
```

Тести не потребують мережі та ключів; логи пишуться у тимчасову теку.

## Структура проєкту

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

## Відомі обмеження

1. **Instagram.** Instaloader нестабільний: Instagram часто вимагає авторизацію або обмежує запити. Якщо помилка трапилась посеред скрапінгу, частковий результат не використовується.
2. **Пауза між постами.** `INSTAGRAM_REQUEST_DELAY` застосовується після кожного поста: 20 постів при 2 с дають щонайменше 38 с очікування.
3. **Квота Watchmode.** Кожна перевірка назви — це пошук і запит джерел (по кредиту); плюс запит каталогу раз на добу на регіон.
4. **Watchmode `types=tv`.** Значення фільтра взято з документації; живий запит із вашим ключем не перевірявся. Тип результату додатково фільтрується в коді.
5. **Пласка структура пакетів.** Пакети `config`, `models`, `utils` встановлюються як top-level; для публікації в PyPI варто перейти на `src/date_assistant/`.
6. **OpenRouter.** Карантини й паузи зберігаються між запусками в `.cache/openrouter_state.json` (видаліть файл для скидання); якість безкоштовних моделей різниться — слабкі виключайте через `OPENROUTER_MODELS_BLOCKLIST`.
7. **Назви моделей** (`CLAUDE_MODEL`, `OPENAI_MODEL`) із часом застарівають — за помилки «model not found» оновіть значення в `.env`.

## Дані та приватність

Текст bio, хештегів і підписів надсилається вибраному LLM-провайдеру. Обробляйте лише профілі, дані яких дозволено аналізувати, і враховуйте правила Instagram та політику провайдера. Інтереси — оцінка моделі, а не факт. Вміст профілю передається в промпт як недовірені дані (system-промпт забороняє виконувати інструкції з нього).
