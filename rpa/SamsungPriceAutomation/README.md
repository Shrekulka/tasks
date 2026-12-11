# Samsung price automation (UiPath Studio)

![UiPath Studio](https://img.shields.io/badge/UiPath%20Studio-2026.0.204-FA4616)
![Expressions](https://img.shields.io/badge/expressions-VB.NET-512BD4)
![Verification](https://img.shields.io/badge/verification-Python%203.8%2B-3776AB)

[Русский](README.md) · **English**

A solution for a Junior RPA Developer test assignment: a UiPath Studio solution made of two independent processes.

1. **Process 1, `SamsungScraping`,** collects the "Samsung smartphones" section of three Ukrainian electronics shops (COMFY, Foxtrot, MOYO) and saves one Excel file per shop.
2. **Process 2, `SamsungComparison`,** reads those three files, finds the same models, picks the lowest price among in-stock offers and writes two Excel files: the minimum prices, and every other row with a reason for each.

Data snapshot: **26 November 2026**.

## Table of contents

- [At a glance](#at-a-glance)
- [The assignment](#the-assignment)
- [How ambiguous points were interpreted](#how-ambiguous-points-were-interpreted)
- [Results](#results)
- [Project diagram](#project-diagram)
- [How process 1 works (SamsungScraping)](#how-process-1-works-samsungscraping)
- [How process 2 works (SamsungComparison)](#how-process-2-works-samsungcomparison)
- [What to run and how](#what-to-run-and-how)
- [Verification](#verification)
- [Features, assumptions and limitations](#features-assumptions-and-limitations)
- [Possible improvements](#possible-improvements)
- [Repository structure](#repository-structure)
- [Data and disclaimer](#data-and-disclaimer)
- [License](#license)
- [Author](#author)

Column names, statuses and file names inside the Excel files are in Russian, as in the original assignment. English glosses are given in the tables below.

## At a glance

| | |
| --- | --- |
| Platform | UiPath Studio **2026.0.204** (STS, Preview), Community licence, macOS. The project is cross-platform, VB expressions |
| What to run | first `SamsungScraping/Main.xaml`, then `SamsungComparison/Main.xaml` |
| Time | scraping takes about 2–3 minutes (00:02:17 in the log), comparison about 6 seconds |
| Outcome | 425 items → **104** minimum prices + **321** other rows, 104 + 321 = 425 |
| Verification | independent re-computation in Python and a control test A–D with four edits of the input files |

Short on time? Look at the [screenshots](#results), the files in [`results/2026-11-26`](results/2026-11-26) and the [control test protocol](docs/test_protocol.txt).

## The assignment

Two processes have to be built in UiPath Studio.

**Process 1. Data scraping**

1. Open three shops of your choice that sell electronics (comfy, foxtrot, hotline and so on).
2. On each of them go to the "Samsung smartphones" section.
3. For every product on all pages of the section get: name, price, link to the product and link to the site.
4. Save the data to a separate Excel file for each site.

**Process 2. Data comparison**

1. Compare the three files produced by one scraping run.
2. Find the same smartphone models in all three files.
3. Compare their prices and determine the minimum.
4. Save the rows with minimum prices to a separate Excel file named "Минимальная стоимость" (Minimum price).
5. Save the remaining rows to another Excel file (any name).
6. Send the resulting files by e-mail (this step happens outside the repository).

The solution must be built in UiPath Studio. Deliverables: the Excel files and the project archive.

## How ambiguous points were interpreted

| Point of the assignment | Interpretation | Why |
| --- | --- | --- |
| "The same models" | the same factory code `SM-…` in the product title | the code includes model, memory size, colour and region, so there are no false matches by title text |
| "Three files from one process" | three files written by one scraping run | process 2 checks the spread of the files' write times (30 minutes by default) |
| "Determine the minimum price" | the minimum among in-stock offers with a price above zero | the price of an unavailable item cannot be a real minimum, so an availability column was added to the files |
| "Link to the site" | the address of the shop's home page | the column is added to every row by the shared workflow `Common_ValidateAndSave.xaml` |
| "Remaining rows to another Excel" | the file `Остальные записи.xlsx` (Other rows) with a status column | the status states why a row did not make it into the minimum file |

## Results

| Step | Result |
| --- | --- |
| Process 1, input rows | COMFY 169, Foxtrot 109, MOYO 147, **425** in total |
| Process 2, `Минимальная стоимость.xlsx` | **104** models (COMFY 98, Foxtrot 6) |
| Process 2, `Остальные записи.xlsx` | **321** rows, each with a status |
| Control | 104 + 321 = 425, no row lost |

Distribution of rows by status in `Остальные записи.xlsx`:

| Status (Russian, as in the file) | Rows | Meaning |
| --- | ---: | --- |
| Цена равна минимальной, выбран другой магазин (price equals the minimum, another shop chosen) | 193 | the same product costs the same in another shop, the winner is chosen by priority |
| Модель есть только в 2 из 3 магазинов (model exists in only 2 of 3 shops) | 58 | nothing to compare with |
| Модель есть только в 1 из 3 магазинов (model exists in only 1 of 3 shops) | 46 | the same |
| Нет в наличии (out of stock) | 15 | out of stock in this shop while other shops have it |
| Нет кода модели SM-… в названии на сайте, по коду не сопоставлялся (no model code in the title, not matched) | 9 | 8 refurbished items on MOYO and 1 Foxtrot card without an article number |

In the minimum-price file the column `Основание` (basis) explains the choice: for 91 models the price is identical in 3 shops, for 11 in 2 shops, and for 2 the item is in stock in one shop only.

Sample rows from `Минимальная стоимость.xlsx`:

| Code | Title | Price, UAH | Shop |
| --- | --- | ---: | --- |
| SM-S948BZVDEUC | Смартфон Samsung Galaxy S26 Ultra 12/256Gb Cobalt Violet (SM-S948BZVDEUC) | 57199 | comfy.ua |
| SM-A276BZKBEUC | Смартфон Samsung Galaxy A27 5G 6/128Gb Black (SM-A276BZKBEUC) | 14399 | comfy.ua |
| SM-A576BDBDEUC | Смартфон Samsung Galaxy A57 8/256Gb Awesome Navy (SM-A576BDBDEUC) | 25399 | comfy.ua |

<table>
  <tr>
    <td><img src="docs/img/01_designer_scraping.png" alt="SamsungScraping: Main.xaml in the UiPath Studio designer"></td>
    <td><img src="docs/img/02_output_scraping.png" alt="SamsungScraping run: declared on the site versus collected"></td>
  </tr>
  <tr>
    <td align="center">Process 1 in the designer</td>
    <td align="center">Process 1 run: declared on the site vs. collected</td>
  </tr>
  <tr>
    <td><img src="docs/img/04_designer_comparison.png" alt="SamsungComparison: Main.xaml in the UiPath Studio designer"></td>
    <td><img src="docs/img/05_output_comparison.png" alt="SamsungComparison run: 425 input rows = 104 minimum + 321 other"></td>
  </tr>
  <tr>
    <td align="center">Process 2 in the designer</td>
    <td align="center">Process 2 run: control line 425 = 104 + 321</td>
  </tr>
</table>

The other screenshots (the MOYO scraping run, the Python check, the control test log) are in [`docs/img`](docs/img).

## Project diagram

### Data flow

```mermaid
flowchart LR
    subgraph SITES["Shops, section Samsung smartphones"]
        COMFY["COMFY<br/>comfy.ua"]
        FOXTROT["Foxtrot<br/>foxtrot.com.ua"]
        MOYO["MOYO<br/>moyo.ua"]
    end

    subgraph P1["Process 1: SamsungScraping"]
        MAIN1["Main.xaml<br/>Try/Catch and Retry Scope<br/>for every shop"]
        SC["Scrape_Comfy.xaml"]
        SF["Scrape_Foxtrot.xaml"]
        SM["Scrape_Moyo.xaml"]
        COMMON["Common_ValidateAndSave.xaml<br/>completeness check and Excel writer"]
    end

    XC["comfy.xlsx"]
    XF["foxtrot.xlsx"]
    XM["moyo.xlsx"]

    subgraph P2["Process 2: SamsungComparison"]
        CMP["Main.xaml<br/>input validation, matching by code SM-…,<br/>minimum selection, self-check"]
    end

    MIN["Минимальная стоимость.xlsx<br/>104 models"]
    REST["Остальные записи.xlsx<br/>321 rows with a status"]
    PY["verification/expected.py<br/>independent re-computation"]

    MAIN1 --> SC
    MAIN1 --> SF
    MAIN1 --> SM
    COMFY --> SC
    FOXTROT --> SF
    MOYO --> SM
    SC --> COMMON
    SF --> COMMON
    SM --> COMMON
    COMMON --> XC
    COMMON --> XF
    COMMON --> XM
    XC --> CMP
    XF --> CMP
    XM --> CMP
    CMP --> MIN
    CMP --> REST
    XC -.-> PY
    XF -.-> PY
    XM -.-> PY
    MIN -.-> PY
    REST -.-> PY
```

Solid arrows show the work of the processes, dotted arrows show the independent check: the Python script takes the same three files and re-checks the result.

### Comparison logic in process 2

```mermaid
flowchart TD
    IN["Three files: comfy, foxtrot, moyo<br/>425 rows"] --> CHK{"Files present, written<br/>by one run, columns correct?"}
    CHK -- "no" --> STOP["Stop with a clear message"]
    CHK -- "yes" --> CODE{"Title contains<br/>a model code SM-…?"}
    CODE -- "no" --> S1["No model code<br/>9 rows"]
    CODE -- "yes" --> CNT{"Code found in<br/>all three shops?"}
    CNT -- "no" --> S2["Model exists in only N of 3 shops<br/>58 + 46 rows"]
    CNT -- "yes" --> STOCK{"At least one offer<br/>in stock with a price?"}
    STOCK -- "no" --> S3["Out of stock in every shop"]
    STOCK -- "yes" --> MINP["m = lowest price among<br/>in-stock offers"]
    MINP --> ROW{"Row of this shop"}
    ROW -- "out of stock" --> S4["Out of stock<br/>15 rows"]
    ROW -- "price above m" --> S5["More expensive than the minimum"]
    ROW -- "price equals m" --> TIE{"Is this shop first by priority<br/>among shops priced m?"}
    TIE -- "yes" --> WIN["Минимальная стоимость.xlsx<br/>104 rows"]
    TIE -- "no" --> S6["Price equals the minimum,<br/>another shop chosen<br/>193 rows"]
```

Shop priority for equal prices: `comfy.ua`, then `foxtrot.com.ua`, then `moyo.ua`. On the real data the branches "more expensive than the minimum" and "out of stock in every shop" never fire; the [control test](#verification) covers them.

### What process 1 does

```mermaid
flowchart TD
    A["Main.xaml: output folder from the argument<br/>or Documents/UiPath/output"] --> B["Create Folder"]
    B --> C["Retry Scope: Scrape_Comfy.xaml"]
    C --> D["Retry Scope: Scrape_Foxtrot.xaml"]
    D --> E["Retry Scope: Scrape_Moyo.xaml"]
    E --> F["Three Excel files are ready"]
    C -. "error after retries" .-> X["Catch: write to the log<br/>and throw Ошибка сбора данных"]
    D -. "error after retries" .-> X
    E -. "error after retries" .-> X

    subgraph SHOP["Inside every Scrape_*.xaml"]
        S1["Use Application/Browser:<br/>Chrome, the shop section"] --> S2["Get Text: the product counter<br/>that the site shows"]
        S2 --> S3["Extract Data:<br/>all pages of the section"]
        S3 --> S4["Invoke Common_ValidateAndSave.xaml"]
        S4 --> S5{"Collected at least in_MinCoverage<br/>of the declared count?"}
        S5 -- "yes" --> S6["Column Ссылка на сайт,<br/>Create New Workbook and Write Range"]
        S5 -- "no" --> S7["Exception, the file is not overwritten"]
    end
```

## How process 1 works (SamsungScraping)

The `SamsungScraping` project opens the "Samsung smartphones" section of every shop in Chrome, reads the product counter that the site itself shows, extracts the product table from all pages and saves it to Excel.

* **What is collected.** Columns of every file: `Название` (title), `Ссылка Url` (product link), `Цена` (price), `Наличие` (availability), `Ссылка на сайт` (site link). The sheet is named `Comfy`, `Foxtrot` or `Moyo`.
* **Availability.** An empty cell means "in stock". COMFY writes `Товар закончился` (54 of 169 rows), MOYO writes `Товар закінчився` (44 of 147). Foxtrot does not show availability in its listing, so all 109 of its rows are treated as available.
* **Completeness.** The shared workflow `Common_ValidateAndSave.xaml` compares the number of collected rows with the number the site declares. If less than `in_MinCoverage` (0.95 by default) is collected, the process stops and the file is not overwritten.
* **Resilience.** Every shop is wrapped in a Retry Scope (2 retries, 5 seconds pause) and the whole process in Try/Catch: the reason is written to the log and rethrown as an exception.
* **MOYO.** The scraping table has 258 raw rows. 111 rows without a price are dropped: they are colour-variant rows that point to products whose price is already known, plus one card without any price. That is why the site declares 148 items while the file has 147. The dropped rows are written to the log as a warning.
* **Selectors.** The page elements (the product counter and the list container) live in the project's Object Repository, in `SamsungScraping/.objects/`. Without that folder the `Scrape_*` workflows cannot find the elements, so it is kept in the repository.
* **No hard-coded paths.** The output folder is set by the `in_OutputFolder` argument. If it is empty, files go to `Documents/UiPath/output` of the current user.

## How process 2 works (SamsungComparison)

The `SamsungComparison` project reads the three files of process 1, merges them into one table and classifies every row. The decision scheme is shown above.

1. **Input validation.** The three files must exist, be written by one run (write-time spread at most `in_MaxSpreadMinutes`, 30 minutes by default) and contain the columns `Название`, `Ссылка Url`, `Цена`, `Наличие`, `Ссылка на сайт` and at least one row.
2. **Model code.** The last match of the pattern `SM-` followed by letters or digits (at least five characters) is taken from the title. It is the factory code: model, memory size, colour and region.
3. **Classification.** No code → "no model code". The code is missing in some of the three shops → "model exists in only N of 3 shops". No in-stock offer with a price → "out of stock in every shop". Otherwise the lowest price among in-stock offers is computed and every row gets its status.
4. **Choosing the winner.** If several shops offer the minimum price, the shop with the highest priority in `in_PriorityList` wins. All shops with the minimum price are listed in the column `Магазины с мин. ценой` (shops with the minimum price), the reason is in the column `Основание` (basis).
5. **Self-check.** The minimum table cannot contain an out-of-stock item, and the sum of rows of the two result files must equal the number of input rows. Otherwise the process stops with an error.

Columns of the result files:

| File | Columns |
| --- | --- |
| `Минимальная стоимость.xlsx` | `Код`, `Название`, `Цена`, `Цена, грн`, `Магазин`, `Магазины с мин. ценой`, `Основание`, `Ссылка Url`, `Ссылка на сайт` |
| `Остальные записи.xlsx` | `Статус`, `Магазин`, `Код`, `Название`, `Цена`, `Цена, грн`, `Наличие`, `Ссылка Url`, `Ссылка на сайт` |

## What to run and how

### Requirements

* UiPath Studio **2026.0.204** (STS, Preview), Community licence. The project was created in this version and may not open in an earlier one. The screenshots, logs and Excel results in this repository show a complete run.
* Google Chrome with the UiPath extension installed and enabled (check `chrome://extensions`).
* macOS only: if Studio cannot see browser windows, allow it in *Accessibility* and *Screen Recording* in the system settings.
* An internet connection and access to the three shop sites.
* Python 3.8+ and `openpyxl` are needed only for the optional verification.

### Running

1. Open `SamsungPriceAutomation.uipx` in UiPath Studio. Close extra Chrome tabs and any Excel files from the output folder.
2. In the Explorer select the project **SamsungScraping**, open `Main.xaml` and run it. Do not touch the browser for about 2–3 minutes. `comfy.xlsx`, `foxtrot.xlsx` and `moyo.xlsx` appear.
3. Select the project **SamsungComparison**, open `Main.xaml` and run it. A few seconds later `Минимальная стоимость.xlsx` and `Остальные записи.xlsx` are written to the same folder.

The order matters: process 2 reads the files that process 1 creates.

By default the files are saved to `Documents/UiPath/output` of the current user, so no paths need editing. To use another folder, set the same `in_OutputFolder` in both processes.

### Process arguments

**`SamsungScraping/Main.xaml`**

| Argument | Default | Meaning |
| --- | --- | --- |
| `in_MinCoverage` | `0.95` | minimal share of the site-declared item count that must be collected |
| `in_OutputFolder` | empty | empty means `Documents/UiPath/output` |

**`SamsungComparison/Main.xaml`**

| Argument | Default | Meaning |
| --- | --- | --- |
| `in_OutputFolder` | empty | folder with the input and result files, empty means `Documents/UiPath/output` |
| `in_InputFiles` | `comfy.xlsx,foxtrot.xlsx,moyo.xlsx` | names of the input files, strictly in this order |
| `in_MaxSpreadMinutes` | `30` | allowed spread of the input files' write time, minutes |
| `in_PriorityList` | `comfy.ua,foxtrot.com.ua,moyo.ua` | shop priority when prices are equal |
| `in_MinFileName` | `Минимальная стоимость.xlsx` | name of the minimum-price file |
| `in_RestFileName` | `Остальные записи.xlsx` | name of the file with the other rows |

### Expected output

In the Output panel process 1 prints one line per shop and the run time at the end:

```text
[Информация] Выполнение SamsungScraping начато
[Информация] Магазин: comfy.xlsx | заявлено на сайте: 169 | собрано: 169
[Информация] Магазин: foxtrot.xlsx | заявлено на сайте: 109 | собрано: 109
[Информация] Магазин: moyo.xlsx | заявлено на сайте: 148 | собрано: 147
[Информация] Выполнение SamsungScraping завершено in: 00:02:17
```

Process 2 prints the control line:

```text
[Информация] Выполнение SamsungComparison начато
[Информация] Всего входных: 425 | Минимум: 104 | Остальные: 321 | Сумма: 425
[Информация] Выполнение SamsungComparison завершено in: 00:00:06
```

The numbers on live sites will differ: prices, availability and item counts change. There is one success criterion: `Минимум + Остальные` equals the number of input rows.

### Troubleshooting

| Process message (Russian, as in the log) | Cause | What to do |
| --- | --- | --- |
| `…: собрано N строк, на сайте заявлено M` (collected N rows, the site declares M) | less than `in_MinCoverage` of the declared count was collected | the shop may have changed its markup or the page did not finish loading; close extra tabs and run again, and if it repeats, update the selectors in the Object Repository. The previous Excel file is untouched |
| `…: счётчик товаров на сайте не прочитан («…»), полнота сбора не проверена` (the product counter was not read) | the element with the counter was not found | make sure the right shop section is open and update the counter selector if needed |
| `Ошибка сбора данных: …` (from `Main.xaml`) | an error that survived two retries | read the cause after the colon and in the Output panel |
| `ОШИБКА: файлы (…) не найдены в … или записаны разными запусками (разброс больше N мин). Сначала запустите SamsungScraping.` (files not found or written by different runs) | process 2 did not find the three files, or they were created at different times | run process 1 completely first; check that `in_OutputFolder` is the same in both processes |
| `Входные файлы не прошли проверку структуры: …` (input files failed the structure check) | a required column is missing or the file is empty | do not edit the structure of process 1 files by hand; run process 1 again |
| `Обнаружен магазин, не указанный в списке in_PriorityList (…)` (a shop not listed in `in_PriorityList`) | the files contain a shop that `in_PriorityList` does not know | make `in_PriorityList` match the shops |
| `Ошибка самопроверки: …` (self-check error) | the control sum is wrong or an out-of-stock item reached the minimum table | this guards against logic errors: keep the log and the input files for analysis |
| An Excel file is not overwritten or the process does not start | the file is open in Excel | close the files from the output folder and run again |

## Verification

The result was verified in two independent ways.

**1. Re-computation in Python.** The script [`verification/expected.py`](verification/expected.py) recomputes the minimums and statuses from the same three files and prints totals to compare with the UiPath log line.

```bash
python -m venv .venv
.venv/bin/pip install -r verification/requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python verification/expected.py                    # Windows: .venv\Scripts\python
```

Expected output on the committed data: `Всего входных: 425 | Минимум: 104 | Остальные: 321 | Сумма: 425`. All 104 models, prices and shops match the UiPath result. To check another folder, pass the path as an argument: `python verification/expected.py path/to/folder`.

**2. Control test A–D.** On the real data the in-stock prices of all common models are identical, so two branches of the logic never fire. To test them, the results folder was copied and four edits were made in the input files of the copy. The real data was not changed. The inputs and the result are in [`results/test-A-D`](results/test-A-D).

| Test | Edit of the input files | Expected result |
| --- | --- | --- |
| A | MOYO price of `SM-A077FLVGSEK` lowered from 8699 to 8299 | winner moyo.ua, basis "lowest price among in-stock shops"; COMFY and Foxtrot "more expensive than the minimum" |
| B | `SM-A077FZGGSEK` marked as sold out at Foxtrot | winner comfy.ua (moyo.ua also has the minimum); Foxtrot "out of stock" |
| C | the code `SM-A077FZKGSEK` removed from the COMFY title | COMFY "no model code"; Foxtrot and MOYO "model exists in only 2 of 3 shops"; the model is not in the minimums |
| D | `SM-A085FDBGSEK` marked as sold out in all three shops | three rows "out of stock in every shop"; the model is not in the minimums |

After the edits: 102 minimums and 323 other rows (425 in total). The actual UiPath result matched the expectation in all four tests. Details: [`docs/test_protocol.txt`](docs/test_protocol.txt); the run log: [`docs/run_log.txt`](docs/run_log.txt) (log 3).

## Features, assumptions and limitations

* **Matching by factory code, not by title.** Titles differ between shops, the `SM-…` code does not. The price of this decision: rows without a code are not matched (there are 9, visible in `Остальные записи.xlsx`).
* **Minimum only among in-stock items.** An unavailable item cannot be a real minimum price.
* **In-stock prices of all common models are identical** in all shops (most likely the manufacturer's recommended prices, but that is an assumption and the data does not prove it). The "minimum" is therefore a tie and the shop is chosen by priority, as the `Основание` column shows.
* **Foxtrot** does not show availability in its listing, so all its items are treated as available. This is an assumption; it affects the 6 models where Foxtrot holds the minimum.
* **5 % completeness tolerance.** A 100 % requirement would fail on harmless counter mismatches (as with MOYO: 148 versus 147).
* **Selectors are tied to the pages.** If a shop redesigns its page or changes the page title, the Object Repository entries must be updated.
* **The data is live.** Numbers will differ on a new run (COMFY ran a promotion until 30 Nov 2026), so the results of the run are committed to the repository.
* **Parameters are arguments.** Paths, file names, shop priority and tolerances are not hard-coded. The shared scraping part (completeness check and Excel writer) lives in one file, `Common_ValidateAndSave.xaml`, with no code duplication.

## Possible improvements

* Read Foxtrot availability from the product page instead of treating every item as available.
* Add fallback selectors and a page-structure check before scraping starts.
* Run both processes on a schedule in Orchestrator and put the results into a shared folder.
* Automate packaging with `uip solution pack` and move the Python check into CI.

## Repository structure

```text
.
├── SamsungPriceAutomation.uipx      UiPath solution manifest (open this file in Studio)
├── resources/                       solution resource definitions generated by Studio
├── SamsungScraping/                 process 1
│   ├── Main.xaml                    orchestrator: three shops in a row, Retry Scope and Try/Catch
│   ├── Scrape_Comfy.xaml            one workflow per shop
│   ├── Scrape_Foxtrot.xaml
│   ├── Scrape_Moyo.xaml
│   ├── Common_ValidateAndSave.xaml  shared completeness check and Excel writer
│   ├── .objects/                    Object Repository: selectors used by the Scrape_* workflows
│   ├── .settings/, .project/        project settings and Studio service files
│   ├── entry-points.json
│   └── project.json
├── SamsungComparison/               process 2
│   ├── Main.xaml                    input validation, matching, minimum selection, self-check
│   ├── entry-points.json
│   └── project.json
├── results/
│   ├── 2026-11-26/                  real run: comfy, foxtrot, moyo and the two result files
│   └── test-A-D/                    control test: edited inputs and the result
├── verification/
│   ├── expected.py                  independent re-computation in Python
│   └── requirements.txt
├── docs/
│   ├── test_protocol.txt            protocol of the control test A–D
│   ├── run_log.txt                  UiPath run logs (shortened, see the file header)
│   └── img/                         screenshots
├── .gitignore
├── .gitattributes
└── README.md
```

## Data and disclaimer

Titles, prices and links in the result files are a snapshot of publicly visible shop listings, collected for demonstration. This project is not affiliated with COMFY, Foxtrot, MOYO or Samsung; all trademarks belong to their owners. Before running the scraper repeatedly, check each shop's terms of use and `robots.txt`.

## License

No licence is specified: the default copyright applies and all rights are reserved. The code is published for review.

## Author

[@Shrekulka](https://github.com/Shrekulka)
