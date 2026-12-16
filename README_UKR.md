[English](README.md) | [Русский](README_RUS.md) | **Українська**

# Tasks: Комерційні, тестові та прикладні проєкти

У цьому репозиторії зібрані клієнтські проєкти, оплачувані тестові завдання та особисті інструменти. Для ознайомлення з моїм профілем та навчальними проєктами перейдіть на [головну сторінку](https://github.com/Shrekulka).

## Зміст

- [Data Science та аналітика](#data-science-та-аналітика)
- [AI та LLM](#ai-та-llm)
- [Веб-бекенд](#веб-бекенд)
- [Telegram-боти](#telegram-боти)
- [Парсинг та дані](#парсинг-та-дані)
- [Автоматизація та RPA](#автоматизація-та-rpa)
- [DevOps та системні завдання](#devops-та-системні-завдання)

## Data Science та аналітика

| Проєкт | Опис |
| --- | --- |
| [CIB analysis](./trementum_cib_analysis) | Конфігурований Python-пайплайн для аналізу постів у соцмережах. Статистичні нульові моделі (перестановочні тести), аналіз графів (NetworkX), тематична розмітка, оцінка впливу та ізольована LLM-класифікація (OpenRouter). Включає 72 тести pytest, аналіз чутливості та PDF-звіт. |

## AI та LLM

| Проєкт | Опис |
| --- | --- |
| [AI Radar](./airadar) | Django-додаток на API freeserp.ai: каталог з фільтрами, дашборд, порівняння 2–3 сайтів, опціональний AI-вердикт. 90 офлайн-тестів. |
| [Lisovi porady](./forest_advice_bot) | Telegram RAG-бот на PostgreSQL + pgvector з безкоштовними моделями OpenRouter. Юніт та інтеграційні тести. |
| [Figma Style Transfer](./python_style_extractor) | Витягує два файли Figma, переносить палітру, типографіку та тіні, рендерить адаптивну сторінку, перевіряє результат на трьох в'юпортах. |
| [date_assistant](./date_assistant) | Профіль Instagram → інтереси → рекомендація серіалу → перевірка доступності у Watchmode; за замовчуванням безкоштовні моделі OpenRouter, опційно Claude, OpenAI та DeepSeek; mock-режими й офлайн-тести. |

## Веб-бекенд

| Проєкт | Опис |
| --- | --- |
| [order-management-service](./order-management-service) | Клієнти, товари та замовлення для ERP K2: DRF серіалізатори, Swagger/ReDoc, pytest, Docker. |
| [task_manager](./task_manager) | Таск-борд на Django + HTMX з конфігураціями для розробки та продакшену (Nginx, PostgreSQL). |

## Telegram-боти

| Проєкт | Опис |
| --- | --- |
| [auto_ria_tracker](./auto_ria_tracker) | Перевіряє оголошення AUTO.RIA за розкладом, порівнює з локальною базою SQLite та надсилає оповіщення через aiogram 3. |
| [solana-webwallet](https://github.com/Shrekulka/solana-webwallet) | Окремий репозиторій: бот-гаманець для Solana. |

## Парсинг та дані

| Проєкт | Опис |
| --- | --- |
| [teremok_parser_task](./scraper/teremok_parser_task) | Оплачуване тестове завдання: 200 останніх оголошень у 5 категоріях, дві стратегії відбору, дворівнева дедуплікація, валідація перед експортом. |
| [braincomua_project](./braincomua_project) | Один каталог товарів, спарсений трьома способами (Requests, Selenium, Playwright) та збережений через моделі Django. |
| [artikul_price_tracker](./scraper/artikul_price_tracker) | Selenium-трекер цін для Foxtrot і Rozetka (Wildberries опційно): на вході артикули або посилання, на виході звіт Excel та історія в CSV. |
| [email_sorter_pro](./email_sorter_pro) | Сортує великі списки email за країною домену; потоковий дизайн для файлів до 200 ГБ. |

## Автоматизація та RPA

| Проєкт | Опис |
| --- | --- |
| [SamsungPriceAutomation](./rpa/SamsungPriceAutomation) | UiPath: парсинг трьох магазинів, порівняння цін, результати в Excel, протокол тестування. |
| [email_blast](./email_blast) | Надсилає персоналізовані розсилки з CSV-файлів та логує кожну доставку. |

## DevOps та системні завдання

| Галузь | Підтвердження |
| --- | --- |
| Контейнери, dev і prod | [order-management-service](./order-management-service/docker-compose.yml), [task_manager](./task_manager/docker-compose.prod.yml), [forest_advice_bot](./forest_advice_bot/docker-compose.yml), [email_sorter_pro](./email_sorter_pro/Dockerfile) |
| Сервер застосунків | [Конфігурація Gunicorn](./airadar/gunicorn.conf.py) |
| Внутрішня будова Linux | [fat32_disk_emulation](./fat32_disk_emulation): консольний емулятор 20 МБ образу FAT32 (dir, cd, mkdir, create, cat, rename) |