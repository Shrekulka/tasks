**English** | [Русский](README_RUS.md) | [Українська](README_UKR.md)

# 🎬 Date Assistant

**AI-powered series recommendations based on a public Instagram profile.**

## About

**Date Assistant** is a Python CLI that reads the text of a public Instagram profile (bio, hashtags, captions), uses an LLM to infer interests, recommends a TV series and checks its availability on the selected streaming platforms.

> **Status: MVP.** The unit tests need no network or keys and **do not prove** that real Instagram, LLM or Watchmode access works.

## How it works

1. **Preflight.** Configuration and platform names are validated before any paid step; for Watchmode it also checks that the platforms exist in the region.
2. **Profile.** Instaloader fetches the bio and a limited number of posts.
3. **Interests.** The LLM returns JSON; it is validated with a pydantic schema. If invalid, the request is repeated, and with OpenRouter it goes to the next model.
4. **Series.** The LLM proposes one primary series and alternatives.
5. **Availability.** Watchmode: a series counts as available only for the selected access types (default: subscription or free; rent/buy do not count). The primary title is checked first, then the alternatives.
6. **Result.** If an alternative is available, the CLI states clearly that the description refers to the original recommendation.

## Architecture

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

## Installation

Requires Python **3.11+**.

```bash
cd date_assistant
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt            # application
# or for development (pytest, ruff, mypy):
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Put the key of **one** LLM provider (default: `OPENROUTER_API_KEYS`) and `WATCHMODE_API_KEY` into `.env` (or set `STREAMING_PROVIDER=mock`). Never commit `.env`.

## `.env` settings

| Variable | Purpose | Default |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` | openrouter, claude, openai, deepseek | `openrouter` |
| `OPENROUTER_API_KEYS` | key(s), comma-separated | — |
| `OPENROUTER_MODELS`, `OPENROUTER_MODELS_BLOCKLIST` | pin / exclude models | empty |
| `OPENROUTER_DEADLINE`, `OPENROUTER_MAX_MODELS_TRIED`, `OPENROUTER_TIMEOUT` | time budget (s) / models tried / request timeout | `90`, `5`, `30` |
| `OPENROUTER_MAX_LIMITED_MODELS`, `OPENROUTER_RATE_PAUSE` | distinct providers with 429 tolerated / pause (s) | `2`, `60` |
| `OPENROUTER_MIN_COMPLETION_TOKENS`, `OPENROUTER_REASONING_EFFORT` | minimum answer tokens (reasoning counts toward the limit) / reasoning effort | `4096`, `low` |
| `OPENROUTER_STATE_FILE` | memory between runs (`off` disables) | `.cache/openrouter_state.json` |
| other `OPENROUTER_*` | see `.env.example` and `docs/openrouter.md` | |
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

An empty value means “not set”: the error is reported before the run. Allowed platforms are the keys of `config_data/platform_aliases.json`; add a new platform there, no code change needed.

`--mock-instagram` replaces only the Instagram source: the LLM stays real and needs a key. Without `WATCHMODE_API_KEY` you must explicitly set `STREAMING_PROVIDER=mock`.

## OpenRouter: free models

`DEFAULT_LLM_PROVIDER=openrouter` — the app fetches `GET /models` itself, keeps only `:free` models with **zero price**, text input/output and context of at least `OPENROUTER_MIN_CONTEXT`, and iterates over them. You do not put model names into `.env` (you may only pin or exclude via `OPENROUTER_MODELS` / `OPENROUTER_MODELS_BLOCKLIST`).

| OpenRouter response | Action |
|---|---|
| 429 **without** `X-RateLimit-*` (model provider limit, `upstream_provider_shared_pool`) | next **model**, same key |
| 429 **with** `X-RateLimit-*` (platform limit) | global pause, keys are not rotated |
| 401, 402 `openrouter_key_limit` | next **key**, same model |
| 402 account credits / budget | stop: another key will not help |
| 404 “no longer available”, 403 “only available on” | model is excluded for a while |
| 400: request does not suit the model (e.g. “requires tools”) | model is excluded for a day |
| answer truncated (`finish_reason=length`) or empty | discarded, next model |
| answer fails JSON-schema validation | next model within the same call |
| two network failures in a row or `OPENROUTER_DEADLINE` exceeded | stop with a clear error |

Several keys **do not raise** limits (per OpenRouter's documentation capacity is governed globally): they only insure against a revoked key. Do not create extra accounts to bypass limits. The model that actually answered is shown at the end of the output. Details: `docs/openrouter.md`.

## Usage

```bash
python main.py natasha_travels
python main.py @natasha_travels --llm openai
python main.py natasha_travels --mock-instagram --platforms netflix prime
python main.py --config      # settings (secrets masked)
python main.py --list-models # free OpenRouter models: what to pin or exclude
python main.py --help
```

Exit codes: `0` success, `1` error, `130` interrupted (Ctrl+C).

## Tests

```bash
python -m pytest -q
ruff check . && mypy . --ignore-missing-imports --exclude tests
```

Tests need no network or keys; logs go to a temporary directory.

## Project structure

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

## Known limitations

1. **Instagram.** Instaloader is fragile: Instagram often requires login or rate-limits requests. If scraping fails midway, the partial result is discarded.
2. **Delay between posts.** `INSTAGRAM_REQUEST_DELAY` is applied after each post: 20 posts at 2 s means at least 38 s of waiting.
3. **Watchmode quota.** Each title check is a search plus a sources request (one credit each); plus one catalog request per region per day.
4. **Watchmode `types=tv`.** The filter value comes from the documentation; it was not verified live with your key. The result type is additionally filtered in code.
5. **Flat package layout.** `config`, `models`, `utils` are installed as top-level packages; for PyPI publishing move to `src/date_assistant/`.
6. **OpenRouter.** Quarantines and pauses persist between runs in `.cache/openrouter_state.json` (delete the file to reset); free-model quality varies — exclude weak ones via `OPENROUTER_MODELS_BLOCKLIST`.
7. **Model names** (`CLAUDE_MODEL`, `OPENAI_MODEL`) age over time — on a “model not found” error update the value in `.env`.

## Data and privacy

The bio, hashtags and captions are sent to the selected LLM provider. Process only profiles you are allowed to analyse and follow Instagram's rules and the provider's data policy. Interests are a model estimate, not a fact. Profile content enters the prompt as untrusted data (the system prompt forbids following instructions found in it).
