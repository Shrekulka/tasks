**English** | [Русский](README_RUS.md) | [Українська](README_UKR.md)

# Tasks: Commercial, Test & Applied Projects

This repository contains client work, paid test assignments, and personal tools. For a structured overview of my profile and learning projects, please visit the [main profile](https://github.com/Shrekulka).

## Contents

- [Data Science & Analytics](#data-science--analytics)
- [AI and LLM](#ai-and-llm)
- [Web backend](#web-backend)
- [Telegram bots](#telegram-bots)
- [Scraping and data](#scraping-and-data)
- [Automation and RPA](#automation-and-rpa)
- [DevOps and Systems](#devops-and-systems)

## Data Science & Analytics

| Project | Description |
| --- | --- |
| [CIB analysis](./trementum_cib_analysis) | Configurable Python pipeline for analyzing social media posts. Statistical null models (permutation tests), graph analysis (NetworkX), narrative tagging, impact assessment, and isolated LLM classification (OpenRouter). Includes 72 pytest tests, sensitivity analysis, and PDF report. |

## AI and LLM

| Project | Description |
| --- | --- |
| [AI Radar](./airadar) | Django app on the freeserp.ai API: catalog with filters, dashboard, comparison of 2–3 sites, optional AI verdict. 90 offline tests. |
| [Lisovi porady](./forest_advice_bot) | Telegram RAG bot on PostgreSQL + pgvector with free OpenRouter models. Unit and integration tests. |
| [Figma Style Transfer](./python_style_extractor) | Extracts two Figma files, transfers palette, type and shadows, renders a responsive page, checks the result on three viewports. |
| [date_assistant](./date_assistant) | Instagram profile → interests → series recommendation → availability check on Watchmode; OpenRouter free models by default, Claude, OpenAI and DeepSeek optional; mock modes and offline tests. |

## Web backend

| Project | Description |
| --- | --- |
| [order-management-service](./order-management-service) | Clients, products and orders for the K2 ERP: DRF serializers, Swagger/ReDoc, pytest, Docker. |
| [task_manager](./task_manager) | Django + HTMX task board with development and production configs (Nginx, PostgreSQL). |

## Telegram bots

| Project | Description |
| --- | --- |
| [auto_ria_tracker](./auto_ria_tracker) | Checks AUTO.RIA listings on a schedule, compares them with a local SQLite database and sends alerts through aiogram 3. |
| [solana-webwallet](https://github.com/Shrekulka/solana-webwallet) | Separate repository: wallet bot for Solana. |

## Scraping and data

| Project | Description |
| --- | --- |
| [teremok_parser_task](./scraper/teremok_parser_task) | Paid test assignment: 200 latest listings in 5 categories, two selection strategies, two-level deduplication, validation gate before export. |
| [braincomua_project](./braincomua_project) | One product catalog scraped three ways (Requests, Selenium, Playwright) and stored through Django models. |
| [artikul_price_tracker](./scraper/artikul_price_tracker) | Selenium price tracker for Foxtrot and Rozetka (Wildberries optional): article numbers or URLs in, Excel report and CSV history out. |
| [email_sorter_pro](./email_sorter_pro) | Sorts large e-mail lists by country of the domain; streaming design for files up to 200 GB. |

## Automation and RPA

| Project | Description |
| --- | --- |
| [SamsungPriceAutomation](./rpa/SamsungPriceAutomation) | UiPath: scraping of three shops, price comparison, results in Excel, test protocol. |
| [email_blast](./email_blast) | Sends personalized newsletters from CSV files and logs every delivery. |

## DevOps and Systems

| Area | Evidence |
| --- | --- |
| Containers, dev and prod | [order-management-service](./order-management-service/docker-compose.yml), [task_manager](./task_manager/docker-compose.prod.yml), [forest_advice_bot](./forest_advice_bot/docker-compose.yml), [email_sorter_pro](./email_sorter_pro/Dockerfile) |
| Application server | [Gunicorn config](./airadar/gunicorn.conf.py) |
| Linux internals | [fat32_disk_emulation](./fat32_disk_emulation): console emulator of a 20 MB FAT32 image (dir, cd, mkdir, create, cat, rename) |