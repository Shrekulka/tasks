[English](README.md) | **Русский** | [Українська](README_UKR.md)

# Tasks: Коммерческие, тестовые и прикладные проекты

В этом репозитории собраны клиентские проекты, оплачиваемые тестовые задания и личные инструменты. Для ознакомления с моим профилем и учебными проектами перейдите на [главную страницу](https://github.com/Shrekulka).

## Содержание

- [Data Science и аналитика](#data-science-и-аналитика)
- [AI и LLM](#ai-и-llm)
- [Веб-бэкенд](#веб-бэкенд)
- [Telegram-боты](#telegram-боты)
- [Парсинг и данные](#парсинг-и-данные)
- [Автоматизация и RPA](#автоматизация-и-rpa)
- [DevOps и системные задачи](#devops-и-системные-задачи)

## Data Science и аналитика

| Проект | Описание |
| --- | --- |
| [CIB analysis](./trementum_cib_analysis) | Конфигурируемый Python-конвейер для анализа постов в соцсетях. Статистические нулевые модели (перестановочные тесты), анализ графов (NetworkX), тематическая разметка, оценка воздействия и изолированная LLM-классификация (OpenRouter). Включает 72 теста pytest, анализ чувствительности и PDF-отчет. |

## AI и LLM

| Проект | Описание |
| --- | --- |
| [AI Radar](./airadar) | Django-приложение на API freeserp.ai: каталог с фильтрами, дашборд, сравнение 2–3 сайтов, опциональный AI-вердикт. 90 офлайн-тестов. |
| [Lisovi porady](./forest_advice_bot) | Telegram RAG-бот на PostgreSQL + pgvector с бесплатными моделями OpenRouter. Юнит и интеграционные тесты. |
| [Figma Style Transfer](./python_style_extractor) | Извлекает два файла Figma, переносит палитру, типографику и тени, рендерит адаптивную страницу, проверяет результат на трех вьюпортах. |
| [date_assistant](./date_assistant) | Профиль Instagram → интересы → рекомендация сериала → проверка доступности в Watchmode; по умолчанию бесплатные модели OpenRouter, опционально Claude, OpenAI и DeepSeek; mock-режимы и офлайн-тесты. |

## Веб-бэкенд

| Проект | Описание |
| --- | --- |
| [order-management-service](./order-management-service) | Клиенты, товары и заказы для ERP K2: DRF сериализаторы, Swagger/ReDoc, pytest, Docker. |
| [task_manager](./task_manager) | Таск-борд на Django + HTMX с конфигурациями для разработки и продакшена (Nginx, PostgreSQL). |

## Telegram-боты

| Проект | Описание |
| --- | --- |
| [auto_ria_tracker](./auto_ria_tracker) | Проверяет объявления AUTO.RIA по расписанию, сравнивает с локальной базой SQLite и отправляет оповещения через aiogram 3. |
| [solana-webwallet](https://github.com/Shrekulka/solana-webwallet) | Отдельный репозиторий: бот-кошелёк для Solana. |

## Парсинг и данные

| Проект | Описание |
| --- | --- |
| [teremok_parser_task](./scraper/teremok_parser_task) | Оплачиваемое тестовое задание: 200 последних объявлений в 5 категориях, две стратегии отбора, двухуровневая дедупликация, валидация перед экспортом. |
| [braincomua_project](./braincomua_project) | Один каталог товаров, спарсенный тремя способами (Requests, Selenium, Playwright) и сохраненный через модели Django. |
| [artikul_price_tracker](./scraper/artikul_price_tracker) | Selenium-трекер цен для Foxtrot и Rozetka (Wildberries опционально): на входе артикулы или ссылки, на выходе отчёт Excel и история в CSV. |
| [email_sorter_pro](./email_sorter_pro) | Сортирует большие списки email по стране домена; потоковый дизайн для файлов до 200 ГБ. |

## Автоматизация и RPA

| Проект | Описание |
| --- | --- |
| [SamsungPriceAutomation](./rpa/SamsungPriceAutomation) | UiPath: парсинг трех магазинов, сравнение цен, результаты в Excel, протокол тестирования. |
| [email_blast](./email_blast) | Отправляет персонализированные рассылки из CSV-файлов и логирует каждую доставку. |

## DevOps и системные задачи

| Область | Подтверждение |
| --- | --- |
| Контейнеры, dev и prod | [order-management-service](./order-management-service/docker-compose.yml), [task_manager](./task_manager/docker-compose.prod.yml), [forest_advice_bot](./forest_advice_bot/docker-compose.yml), [email_sorter_pro](./email_sorter_pro/Dockerfile) |
| Сервер приложений | [Конфигурация Gunicorn](./airadar/gunicorn.conf.py) |
| Внутренности Linux | [fat32_disk_emulation](./fat32_disk_emulation): консольный эмулятор 20 МБ образа FAT32 (dir, cd, mkdir, create, cat, rename) |