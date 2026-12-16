# Samsung price comparison automation in UiPath Studio

![UiPath Studio](https://img.shields.io/badge/UiPath%20Studio-2026.0.204-FA4616)
![Expressions](https://img.shields.io/badge/expressions-VB.NET-512BD4)
![Platform](https://img.shields.io/badge/platform-macOS%20cross--platform-lightgrey)
![Verification](https://img.shields.io/badge/verification-Python%203.8%2B-3776AB)

**English** · [Русский](README_RUS.md) · [Українська](README_UKR.md)

A solution for a Junior RPA Developer test assignment: one UiPath Solution made of two projects. The first project scrapes the "Samsung smartphones" section of three online shops, the second compares the collected data and picks the lowest prices.

> **Result.** `SamsungScraping` collects 425 items (COMFY 169, Foxtrot 109, MOYO 147) into three Excel files. `SamsungComparison` finds the models that exist in all three shops, picks the lowest price among in-stock offers and splits the result into two files: **104** rows in `Минимальная стоимость.xlsx` (minimum prices) and **321** rows in `Остальные записи.xlsx` (other rows) with a status for each. Control: 104 + 321 = 425. Data snapshot: **26 November 2026**.
>
> **What to run.** First `SamsungScraping/Main.xaml` (about 2–3 minutes), then `SamsungComparison/Main.xaml` (about 7 seconds). Details in [14. Running the project](#14-running-the-project).

## At a glance

| | |
| --- | --- |
| Platform | UiPath Studio **2026.0.204** (STS, Preview), Community licence, macOS. The project is cross-platform (type Portable, .NET 10), expressions in VB.NET |
| Contents | 1 Solution (`.uipx`), 2 projects, **6 custom XAML files**: five in `SamsungScraping` and one in `SamsungComparison` |
| How the processes connect | through Excel files: process 1 writes three files to disk, process 2 reads them |
| Run time | scraping about 2 min 20 s (00:02:17 and 00:02:21 in the logs), comparison 5–7 s |
| Result verification | two self-checks inside process 2, an independent re-computation in Python, a control test A–D with four edits of the input data |
| What the project does not do | it does not send e-mails, does not match products by title similarity, does not check real stock on Foxtrot (see [section 15](#15-limitations-and-possible-improvements)) |

Short on time? Look at the [screenshots](#17-screenshots), the files in [`results/2026-11-26`](results/2026-11-26) and the [control test protocol](docs/test_protocol.txt).

## Table of contents

1. [Task and how it was carried out](#1-task-and-how-it-was-carried-out)
2. [What RPA and UiPath are](#2-what-rpa-and-uipath-are)
3. [Solution architecture](#3-solution-architecture)
4. [Process 1: SamsungScraping](#4-process-1-samsungscraping)
5. [Completeness check and Excel writing](#5-completeness-check-and-excel-writing)
6. [Data structure (DataTable)](#6-data-structure-datatable)
7. [Process 2: SamsungComparison](#7-process-2-samsungcomparison)
8. [Matching models by manufacturer code](#8-matching-models-by-manufacturer-code)
9. [Comparison algorithm: three passes](#9-comparison-algorithm-three-passes)
10. [Statuses and the order of checks](#10-statuses-and-the-order-of-checks)
11. [Actual results](#11-actual-results)
12. [Project evolution: before and after](#12-project-evolution-before-and-after)
13. [Testing and verification](#13-testing-and-verification)
14. [Running the project](#14-running-the-project)
15. [Limitations and possible improvements](#15-limitations-and-possible-improvements)
16. [Questions and answers about the project](#16-questions-and-answers-about-the-project)
17. [Screenshots](#17-screenshots)
18. [Project structure](#18-project-structure)

Then: [data and disclaimer](#data-and-disclaimer), [license](#license), [author](#author).

Notation: the blocks "Remember", "Example", "Pitfall" and "Why" are formatted as quotes; long tables and answers are collapsed into expandable blocks (click the block title). Column names, statuses and file names inside the Excel files are in Russian, as in the original assignment; English glosses are given where they matter.

## 1. Task and how it was carried out

### 1.1. What was required

The assignment: build two processes in UiPath Studio. Building them in UiPath Studio was mandatory. Deliverables: the Excel files and the project archive.

**Process 1. Data scraping**

1. Open three online electronics shops of your choice (comfy, foxtrot, hotline and the like).
2. On each one go to the "Samsung smartphones" section.
3. For every product on all pages of the section get: name, price, link to the product and link to the site.
4. Save the data to a separate Excel file for each site.

**Process 2. Data comparison**

1. Compare the three files produced by one scraping run.
2. Find the same smartphone models in all three files.
3. Compare their prices and determine the minimum.
4. Save the rows with the minimum prices to a separate Excel file named "Минимальная стоимость" (Minimum price).
5. Save the remaining rows to another Excel file (any name).
6. Send the resulting files by e-mail (this step happens outside the repository).

### 1.2. How each item is done in the solution

| Item | What is needed | How it is done |
| --- | --- | --- |
| 1.1 | 3 online electronics shops | COMFY, Foxtrot, MOYO |
| 1.2 | The "Samsung smartphones" section | the section URL is passed in the argument `in_SectionUrl` |
| 1.3 | Name, price, product link, site link for every page of the section | `Extract Table Data` with pagination; the column "Ссылка на сайт" (site link) is added by the shared workflow `Common_ValidateAndSave.xaml` |
| 1.4 | A separate Excel per site | `comfy.xlsx`, `foxtrot.xlsx`, `moyo.xlsx` |
| 2.1 | Compare three files "from one process" | process 2 reads the three files and checks by write time that they come from one run (spread of at most 30 minutes). This is a heuristic, see [section 7](#7-process-2-samsungcomparison) |
| 2.2 | Find the same models in all three files | match by the manufacturer code `SM-…` taken from the product title |
| 2.3 | Compare prices, find the minimum | minimum among in-stock offers |
| 2.4 | Excel "Минимальная стоимость" | `Минимальная стоимость.xlsx` (104 rows) |
| 2.5 | Remaining rows to another Excel | `Остальные записи.xlsx` (321 rows, column "Статус" = status) |
| 2.6 | Send the files in reply to the e-mail | done outside the project: an e-mail with the project archive and five xlsx files. The solution contains no e-mail automation |

What was added beyond the assignment:

| Addition | Why |
| --- | --- |
| Column `Наличие` (availability) in the process 1 files | the price of an unavailable item cannot be a real minimum |
| Completeness check against the site's own counter | the robot learns how many items there should be and does not save incomplete data |
| Self-checks in process 2 | the process stops itself if the row sum does not add up or an unavailable item gets into the minimum |
| Independent Python re-computation and test A–D | verification by a different method and verification of logic branches that real data does not touch |

### 1.3. How ambiguous points of the assignment were interpreted

| Point of the assignment | Interpretation | Why |
| --- | --- | --- |
| "The same models" | the same factory code `SM-…` in the product title | the code includes model, memory size, colour and region; shop titles differ |
| "Three files from one process" | three files written by one scraping run | process 2 compares the write times of the files (tolerance `in_MaxSpreadMinutes`, 30 minutes by default). A check by time does not prove a common run, it only rules out obviously old files |
| "Determine the minimum price" | the minimum among in-stock offers with a price above zero | an unavailable item cannot be a real minimum |
| "Link to the site" | the address of the shop's home page | computed from `in_SectionUrl`: `New System.Uri(...).GetLeftPart(UriPartial.Authority)` |
| "Remaining rows to another Excel" | the file `Остальные записи.xlsx` with a status column | the status states why a row did not make it into the minimum file |

## 2. What RPA and UiPath are

### 2.1. RPA in simple words

**RPA (Robotic Process Automation)** is a software "robot" that repeats routine actions that a person does on a computer: open a site, copy data, paste it into Excel, send an e-mail. The robot does not "think": it follows a predefined scenario (workflow) step by step.

In this project a person would have had to do the following by hand:

1. Open the online shop.
2. Go to the Samsung smartphones category.
3. Find the product cards on all pages.
4. Copy names, prices and links.
5. Paste the data into Excel.
6. Repeat for the two other sites.
7. Compare the three tables and pick the minimum prices.

**UiPath** is the platform on which such scenarios are built. The developer's main tool is **UiPath Studio**. A scenario in Studio is assembled from blocks called activities: "Open browser", "Extract table", "Write to Excel", "If… then…".

In this solution UiPath performs two groups of operations:

| Group | What it does | Where in the project |
| --- | --- | --- |
| UI Automation | interaction with the browser, reading data from pages | `SamsungScraping` |
| Data Processing | table processing, calculations, product matching, saving results | `Common_ValidateAndSave.xaml` and `SamsungComparison` |

> **Remember.** A robot is a sequence of activities. The work of an RPA developer: split the task into steps, choose activities, foresee errors and verify the result.

UiPath is not just a recording of mouse clicks. It lets you create workflows, pass arguments between them, handle errors, validate data and reuse common logic. The project is not a Python script launched from UiPath: the logic is built from activities, and the expressions are written in Visual Basic .NET.

### 2.2. The UiPath platform

| Component | What it is | Python-world analogy |
| --- | --- | --- |
| Studio | the environment for developing scenarios | an IDE (PyCharm) |
| Robot | the program that runs a scenario on a machine | a worker process |
| Orchestrator | the central server: stores processes, starts them on schedule, keeps queues, secrets and logs | cron/scheduler + task queue (Celery/RabbitMQ) + secrets manager + monitoring dashboard |
| Assistant | the application on the user's machine from which scenarios are started | a "run script" shortcut |

An **attended** robot works next to a person and is started by them. An **unattended** robot works without a person on a server or virtual machine, on a schedule or on an event.

```mermaid
flowchart TD
    STUDIO["UiPath Studio<br/>the developer builds and debugs"] -- "Publish" --> PKG["Package .nupkg"]
    subgraph ORCH["Orchestrator: cloud or server"]
        TRG["Triggers<br/>schedule, queue"]
        PRC["Processes<br/>what to run"]
        AST["Assets<br/>settings, passwords"]
        QUE["Queues<br/>work item queues"]
        JOB["Jobs and Logs<br/>runs and journals"]
        TRG --> PRC
        PRC --> JOB
        AST -.-> JOB
        QUE -.-> JOB
    end
    PKG --> PRC
    JOB -- "assigns" --> ROBOT["Robot<br/>Unattended: on a server or VM without a person<br/>Attended: next to a person"]
    ROBOT -. "logs, status" .-> JOB
```

> **Important.** This is general UiPath knowledge, not part of the solution. The project has no Orchestrator, queues or REFramework: the processes are started manually from Studio, that is, in development mode. More about these concepts in the block ["General UiPath knowledge"](#general-uipath-knowledge-not-used-in-the-project) below.

### 2.3. Core UiPath concepts

| Concept | What it means in the project |
| --- | --- |
| Workflow | a separate process or sequence of actions, a `.xaml` file |
| Activity | a single operation: read data, write a file, call another workflow |
| Sequence | a container that runs activities one after another |
| Argument | a parameter through which a workflow receives or returns data |
| Variable | a variable used inside one workflow |
| Invoke Workflow File | a call of another XAML file with arguments |
| DataTable | an in-memory data table, similar to an Excel sheet |
| Object Repository | storage of descriptions of interface elements and selectors |
| Try Catch | exception handling |
| Retry Scope | repeats the nested action on error |

XAML is the workflow description format: Studio draws this XML file as blocks on the canvas.

### 2.4. Activities used in the solution

An activity is one ready-made action block. Names in the interface can be Russian or English; the table shows how they appear in Studio.

| Activity | What it does | Where in the project |
| --- | --- | --- |
| Use Application/Browser (on the canvas "Chrome: …") | opens or finds a Chrome window and runs nested activities inside it | every `Scrape_*` |
| Get Text | reads the text of a page element | the "169 товаров" counter on the site |
| Extract Table Data | extracts a data table from a page, can move to the next pages | every `Scrape_*` |
| Add Data Column | adds a column to a DataTable | "Ссылка на сайт", "Наличие" (Foxtrot), service columns of process 2 |
| Create New Workbook | creates a new xlsx with a sheet | `Common_ValidateAndSave`, process 2 |
| Write Range Workbook | writes a DataTable to a sheet | same places |
| Read Range Workbook | reads an Excel sheet into a DataTable | process 2 |
| Merge Data Table | glues two tables: rows of the second are appended to the first | process 2 |
| Filter Data Table | keeps or removes rows by a condition | process 2 (split into two streams) |
| For Each Row in Data Table | a loop over table rows; the current row is called `CurrentRow` | MOYO, process 2 (three loops) |
| Assign (shown as "Set Variable Value") | writes a value into a variable or a cell | everywhere |
| If | "if… then… else" condition | checks |
| Throw | raises an error (exception) | completeness checks, self-checks |
| Try Catch | catches errors | both `Main.xaml` files |
| Retry Scope | repeats the nested action if it failed | `Main.xaml` of process 1 |
| Invoke Workflow File | runs another `.xaml` and passes arguments to it | `Main.xaml` and `Scrape_*` |
| Log Message | writes a line to the log (Output tab) | everywhere |
| Delay | a pause | 5 seconds in `Scrape_Comfy` |
| Create Folder | creates a folder | `Main.xaml` of process 1 |

### 2.5. Variables and arguments

A variable lives inside one file. An argument is an "input" or "output" of a file: through arguments one workflow passes data to another.

| Direction | Meaning | Example in the project |
| --- | --- | --- |
| In | the value comes in, it cannot be changed from outside | `in_SectionUrl`, `in_FileName` |
| Out | the value is returned outside | not used in the project |
| InOut | comes in and can be changed | `ExtractedData` (the table is passed to `Common_ValidateAndSave`) |

Naming rule: `in_`, `out_`, `io_` for arguments; variables start with a lowercase letter (`totalIn`, `dtAll`). The prefix `dt` marks a DataTable.

The screenshot shows the Invoke Workflow File → Arguments window: on the left the argument names of the called file, on the right the expressions of the calling file. "Put into the argument `in_FileName` of the called file the value of the variable or argument `in_FileName` of the caller." The argument `ExtractedData` has direction InOut and type DataTable.

![Passing arguments to Common_ValidateAndSave: Invoke Workflow File window, Arguments](docs/img/09_invoke_workflow_arguments.png)

*Fig. 2.1. Passing eight arguments to `Common_ValidateAndSave.xaml`.*

> **Pitfall.** A new variable in Studio has type String by default. If you write a number or a table into it, you get an error such as "Integer to String". Change the type: Int32 for integers, DataTable via "Browse for Types…" → `System.Data.DataTable`.

<details>
<summary>DataTable: an Excel sheet in memory (cheat table)</summary>

A DataTable is a table with named columns and rows. Think of an Excel sheet that lives in the robot's memory.

| Название | Ссылка Url | Цена | Наличие |
| --- | --- | --- | --- |
| Смартфон … (SM-S948B…) | https://comfy.ua/… | 57 199 ₴ | |
| Смартфон … (SM-A175F…) | https://comfy.ua/… | 13 999 ₴ | Товар закончился |

| Need | How to write it (VB) |
| --- | --- |
| Number of rows | `ExtractedData.Rows.Count` |
| Cell value in a loop | `CurrentRow("Цена")` (returns Object, then `.ToString()`) |
| Is there a column | `dt.Columns.Contains("Цена")` |
| A copy of a table | `dtComfy.Copy()` |
| A table with only the needed columns, in the needed order | `dt.DefaultView.ToTable(False, "Код", "Название")` |
| A table of unique values of a column | `dt.DefaultView.ToTable(True, "Ссылка Url")` |
| Select rows into a new table | `dt.AsEnumerable().Where(Function(r) ...).CopyToDataTable()` |

</details>

<details>
<summary>VB.NET: the minimum needed to read the project's expressions</summary>

| Construct | Meaning | Example |
| --- | --- | --- |
| `&` | string concatenation | `"Rows: " & n.ToString()` |
| `If(condition, a, b)` | "ternary" choice | `If(x = "", 0, 1)` |
| `AndAlso`, `OrElse` | "AND", "OR" with lazy evaluation: the right part is evaluated only if needed | `a IsNot Nothing AndAlso a.Rows.Count > 0` |
| `<>` | not equal | `r("Цена").ToString().Trim() <> ""` |
| `IsNot Nothing` | the object exists | `ExtractedData IsNot Nothing` |
| `CInt(x)`, `CBool(x)` | convert to Integer, Boolean | `CInt(CurrentRow("МинЦена"))` |
| `Function(x) expression` | a lambda: a small function "for every x" | `Function(r) r("Цена").ToString() <> ""` |
| `","c` | a character (not a string) | `s.Split(","c)` |
| `.Where`, `.Select`, `.Distinct`, `.Count`, `.Any`, `.Min`, `.All` | LINQ queries over collections | process 2 |
| `Regex.Matches(text, pattern)`, `Regex.Replace(...)` | regular expressions (pattern search) | the `SM-…` code, price cleanup |
| `System.IO.Path.Combine(a, b, c)` | join path parts with the right separator | file path |
| `Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)` | the current user's "Documents" folder | the `output` folder |

Example: a fragment of the check from `Common_ValidateAndSave`:

```vb
ExtractedData IsNot Nothing AndAlso ExtractedData.Rows.Count > 0 AndAlso
ExtractedData.DefaultView.ToTable(True, "Ссылка Url").Rows.Count = ExtractedData.Rows.Count AndAlso
ExtractedData.Rows.Count >= CInt(Math.Floor(siteCount * in_MinCoverage))
```

It reads: the table exists, and has rows, and the number of unique links equals the number of rows (no duplicates), and the number of rows is at least `siteCount × 0.95` (rounded down). If any "and" is false, the write branch is not executed.

> **Example.** COMFY: `siteCount = 169`, threshold = `Floor(169 × 0.95) = Floor(160.55) = 160`. Collected 169 ≥ 160, the check passes. If the robot had collected 150 rows, the process would throw an error and would not overwrite the file.

</details>

### 2.6. The project on disk and cross-platform

| What | Purpose |
| --- | --- |
| `Main.xaml`, `Scrape_*.xaml`, `Common_ValidateAndSave.xaml` | the scenarios (workflows) themselves; `.xaml` is an XML file that Studio draws as blocks |
| `project.json` | the project passport: name, main file (`main`), packages (`dependencies`), expression language (`expressionLanguage = VisualBasic`), type (`targetFramework = Portable`, i.e. cross-platform) |
| `project.uiproj`, `entry-points.json` | service description of the project and its entry points with arguments (`in_OutputFolder`, `in_MinCoverage`) |
| `.objects/` | Object Repository: saved selectors of page elements. The project needs it, do not delete |
| `.settings/` | project settings. Needed |
| `.local/`, `.screenshots/`, `.storage/` | generated by Studio (cache, thumbnails). Not stored in the repository: heavy and restored automatically |
| `SamsungPriceAutomation.uipx` | the Solution: lists both projects, opens in Studio |

> **Remember.** `Main.xaml` is specified in `project.json` as the entry point. It must not be renamed: the project starts from it.

Studio on macOS is in Preview status, which defined the constraints:

* Only cross-platform projects are created (type Portable, .NET 10, expression language VB). They may not open in an older Studio.
* The browser is Chrome only, with the UiPath extension installed. Selectors are built in Strict, Fuzzy and Computer Vision modes.
* The Excel activities from the `UiPath.Excel.Activities` package (Workbook activities: Read Range Workbook, Write Range Workbook, Create New Workbook) work without Excel installed, directly with the file. The Excel Add-in is not available on Mac, and it is not needed either.
* Studio initially had no official package feed: it had to be added manually (Manage Packages → Settings → Sources), otherwise the `UiPath.Excel.Activities` package was not found.

### 2.7. Reading the Output panel and debugging

* **Output** is the run log. Levels: Trace, Info, Warning, Error.
* **Locals (in "Debug" mode)** show the values of variables and arguments at the moment of a stop. On a failure look for `$exception` → `Message`: that is the cause.
* **Call stack** is the chain "who called whom", for example `Main → Retry Scope → Scrape_Foxtrot → Common_ValidateAndSave → Get Text`.
* **Error list** (Shift+F7 runs project analysis) must be empty before delivery.
* **Hotkeys:** Cmd+S save, Cmd+Z undo, Cmd+K create a variable from a field, F2 pause element selection in the Extract Table Data wizard.

### General UiPath knowledge not used in the project

<details>
<summary>Project kinds and constructs, REFramework, Orchestrator, exceptions, selectors, Excel, debugging, mapping to Python</summary>

**Project kinds.** Process is an ordinary automated process (the case of this project). Library is a set of shared workflows connected as a package (like a Python module). Test Automation holds test cases that verify processes.

**Constructs for laying out logic.** Sequence is a linear scenario (as in `Main` and `Scrape_*`). Flowchart is for branching, "forks". State Machine is for complex processes with several states and transitions. The project is built on Sequence with conditions and loops: that is enough for a "collect, check, write" process.

**Cross-platform and Windows projects.** Cross-platform (Portable) projects work in Studio on macOS and Linux and use modern UI activities (Use Browser, Extract Table Data). Windows projects support more activities and the classic design mode.

**REFramework** (Robotic Enterprise Framework) is a process template built on a state machine. It processes a set of items (transactions) one at a time and is resilient to failures.

```mermaid
flowchart LR
    INIT["1. Init<br/>reads Config, opens applications"] --> GET["2. Get Transaction Data<br/>takes the next queue item"]
    GET -- "item exists" --> PROC["3. Process Transaction<br/>processes one item"]
    PROC -- "next" --> GET
    GET -- "no items" --> FIN["4. End Process<br/>closes applications, report"]
    PROC -. "System Exception: restart" .-> INIT
```

| State | What it does |
| --- | --- |
| Init | reads settings (`Config.xlsx`), opens the needed applications, signs in to systems |
| Get Transaction Data | takes the next transaction (usually from an Orchestrator queue) |
| Process Transaction | performs the business logic on one transaction |
| End Process | closes applications, sends a report |

`Config.xlsx` has three sheets: Settings, Constants, Assets (names of Orchestrator assets). Secrets are not stored there.

| Error type | What it means | What REFramework does |
| --- | --- | --- |
| Business Rule Exception | the data breaks the rules (a required field is missing, a sum is negative); a retry will not help | marks the transaction Failed, goes to the next one; no retries |
| System Exception | a technical failure (the site does not respond, an element is not found) | closes applications, restarts Init, retries the transaction up to the set number of times |

How this relates to the project: there are no transactions, process 1 handles three sites in turn, process 2 calculates everything in one piece. But the ideas are the same: Retry Scope is a simplified analogue of retries for System Exception, and Throw on incomplete data is an analogue of stopping on an invalid state.

**Orchestrator: core concepts.**

| Concept | Meaning |
| --- | --- |
| Folder | splitting resources between teams or projects (access rights) |
| Machine, Robot | the computer or account on which a process runs |
| Process | a published package ready to run |
| Job | a specific run of a process. Statuses: Pending, Running, Successful, Faulted, Stopped |
| Trigger | an autostart rule: by time, by an item appearing in a queue, by an event |
| Queue | a queue of items to process (durable storage with states) |
| Asset | a value stored on the server: text, number, flag, credentials (login and password), secret |
| Storage Bucket | file storage |
| Logs, Monitoring | run journals, dashboards |

Queue item states: New, In Progress, Successful, Failed, Abandoned (hung in processing), Retried, Deleted.

> **Example.** Where a part of the solution would fit: the section URLs and the `in_MinCoverage` threshold would become Assets (changeable without editing code), the schedule "every day at 8:00" would become a Trigger, and the "declared on the site / collected" log would go to Logs and be watched on a dashboard.

**Exception handling: tools.**

| Tool | What it does | Where in the project |
| --- | --- | --- |
| Try Catch | catches an error and lets you handle it | both `Main` files |
| Catch BusinessRuleException / System.Exception | different branches for different errors | only System.Exception |
| Finally | always executes (release resources) | an empty block |
| Throw / Rethrow | create an error / rethrow a caught one | Throw in the checks |
| Retry Scope | repeat the action on error (or while a condition is false) | three calls of the scrapers |
| Continue On Error | ignore an activity's error | only Create Folder |
| Global Exception Handler | a single handler of unhandled errors | not used |

Principle: catch an error where you can react meaningfully, otherwise write it to the log and rethrow (as in the project).

**Selectors: how the robot finds elements.** A selector is an XML string that describes how to find an element in the interface. For the web, for example: `<webctrl tag='BUTTON' class='btn' data-testid='category-load-more-button' />`.

| Technique | Meaning |
| --- | --- |
| Attributes | the more stable ones (`id`, `data-testid`, `class`), the more reliable |
| Wildcards `*` | part of the value may change: `aaname='Показати ще *'` |
| Variables in a selector | `aaname='{{variable}}'`: dynamic search |
| Anchor | find an element relative to another, reliable one |
| Modes (in modern) | Strict (exact selector), Fuzzy, Computer Vision (by image) |
| Object Repository | selectors are stored separately from workflows and reused |

> **Pitfall.** Do not rely on dynamic values: text with numbers ("Показати ще 24"), auto-generated `id`, the position `idx`. This is exactly what broke the first version of the MOYO button.

**Data and Excel.** DataTable is an in-memory table, the main type for tabular data. List, Dictionary, Array are other VB.NET and .NET collections. Workbook Excel activities work with the file directly, Excel is not needed: suitable for cross-platform and servers. Excel Process Scope with classic activities works through an installed Excel and only on Windows. CSV, Read Text, Write Text are for simple files. Regex searches and cleans text (in the project: the `SM-` code, price, counter).

**Debugging and quality.** Debugging: Breakpoints, Step Into/Over/Out, Slow Step, Highlight, the Locals window, Call Stack. Logging: levels Trace, Info, Warn, Error; log meaningful numbers (like "declared / collected"). Project validation: the Error list window and Workflow Analyzer (naming rules, unused variables and other violations). Tests: Test Cases and Test Suites in Orchestrator; in the project the testing package is connected, but there are no test cases, verification was done by the script `expected.py` and a manual protocol. Versioning: Git. Practices: clear names, annotations, small workflows, no hard-coding, secrets in Orchestrator (not in code or Excel).

**Mapping to Python.**

| UiPath | Python |
| --- | --- |
| DataTable | `pandas.DataFrame` |
| Invoke Workflow File and arguments | a function call with parameters |
| Try Catch / Throw | `try` / `except` / `raise` |
| Retry Scope | a retry decorator (for example, `tenacity`) |
| Regex activities and VB expressions | `re` and list comprehensions |
| Orchestrator Trigger | cron or a scheduler |
| Orchestrator Queue | a task queue (Celery, RabbitMQ) |
| Orchestrator Assets | environment variables and a secrets manager |

</details>

## 3. Solution architecture

### 3.1. The Solution, two projects and six XAML files

This is one UiPath **Solution** with two projects, not two independent processes: `SamsungScraping` runs first, then `SamsungComparison`. The projects are linked only by Excel files on disk.

```mermaid
flowchart TD
    SOL["Solution<br/>SamsungPriceAutomation"] --> P1["Project 1: SamsungScraping<br/>data collection"]
    SOL --> P2["Project 2: SamsungComparison<br/>price comparison"]
    P1 --> M1["Main.xaml<br/>orchestrator"]
    P2 --> M2["Main.xaml<br/>all stages in one file"]
    M1 --> SC["Scrape_Comfy.xaml"]
    M1 --> SF["Scrape_Foxtrot.xaml"]
    M1 --> SM["Scrape_Moyo.xaml"]
    SC --> COM["Common_ValidateAndSave.xaml<br/>shared check and Excel writer"]
    SF --> COM
    SM --> COM
```

*Fig. 3.1. The Solution, two projects and six custom XAML files.*

What matters here:

* The **Solution** (`SamsungPriceAutomation`) is a "container folder" for several projects. It is opened with the `.uipx` file.
* **Project 1** (`SamsungScraping`) collects data. `Main.xaml` only runs three files in turn (it is an orchestrator), and all the site-specific work lives in `Scrape_*.xaml`.
* **`Common_ValidateAndSave.xaml`** is the shared piece called by all three scrapers: the data completeness check and the Excel write. It is written once (the DRY principle, Don't Repeat Yourself).
* **Project 2** (`SamsungComparison`) lives entirely in one `Main.xaml`: input file checks, calculation, writing two files.

> **Why.** If a site changes its layout, only its `Scrape_*.xaml` needs fixing, and it can be run and debugged separately. If the completeness check needs a fix, it is made in one place, not three.

The project has **six** custom XAML files in total:

```text
SamsungScraping/
├── Main.xaml
├── Scrape_Comfy.xaml
├── Scrape_Foxtrot.xaml
├── Scrape_Moyo.xaml
└── Common_ValidateAndSave.xaml

SamsungComparison/
└── Main.xaml
```

### 3.2. How data flows through the solution

```mermaid
flowchart TD
    subgraph PROC1["PROCESS 1: SamsungScraping"]
        MAIN["Main.xaml<br/>Try Catch, three Retry Scopes:<br/>the scrapers run one after another"]
        SC["Scrape_Comfy.xaml<br/>Extract Table Data over all pages<br/>and the site's product counter"]
        SF["Scrape_Foxtrot.xaml<br/>Extract Table Data and the site counter,<br/>then Add Data Column «Наличие»"]
        SM["Scrape_Moyo.xaml<br/>Extract Table Data and the site counter,<br/>then a filter of rows without a price<br/>and normalising «Наличие»"]
        VC["Common_ValidateAndSave<br/>call 1: completeness at least 95%,<br/>links are unique"]
        VF["Common_ValidateAndSave<br/>call 2"]
        VM["Common_ValidateAndSave<br/>call 3"]
        MAIN -- "1" --> SC
        MAIN -- "2" --> SF
        MAIN -- "3" --> SM
        SC --> VC
        SF --> VF
        SM --> VM
    end
    COMFY["COMFY<br/>comfy.ua"] --> SC
    FOXTROT["Foxtrot<br/>foxtrot.com.ua"] --> SF
    MOYO["MOYO<br/>moyo.ua"] --> SM
    VC --> XC["comfy.xlsx<br/>169 rows"]
    VF --> XF["foxtrot.xlsx<br/>109 rows"]
    VM --> XM["moyo.xlsx<br/>147 rows"]
    subgraph PROC2["PROCESS 2: SamsungComparison"]
        CHK["Input check:<br/>files exist, one run within 30 min, columns"]
        MRG["Read ×3, Merge, dtAll<br/>425 rows"]
        PASS["Pass 1: code, price, stock, priority<br/>Pass 2: in how many shops, minimum price<br/>Pass 3: leader, status, basis"]
        FLT["2 × Filter Data Table and self-checks"]
        CHK --> MRG
        MRG --> PASS
        PASS --> FLT
    end
    XC --> CHK
    XF --> CHK
    XM --> CHK
    FLT --> MIN["Минимальная стоимость.xlsx<br/>104 rows"]
    FLT --> REST["Остальные записи.xlsx<br/>321 rows"]
```

*Fig. 3.2. End-to-end data flow: from the sites to the two result files. Every shop has its own scraper; the same file `Common_ValidateAndSave.xaml` is called three times, and each call writes its own xlsx.*

The key idea: **Excel files are the "bridge" between the processes.** Process 1 puts three files on disk, process 2 reads them. So the processes do not depend on each other in code and can be run separately.

Process 2 does not make three separate comparisons (COMFY with Foxtrot, COMFY with MOYO and so on). It merges the data into one in-memory table and applies the same rules to every record.

### 3.3. Purpose of the files

| File | Purpose |
| --- | --- |
| `SamsungPriceAutomation.uipx` | the entry point for opening the solution in UiPath Studio |
| `SamsungScraping/Main.xaml` | drives the scraping process: parameter check, output folder, three scraper calls with Retry Scope, Try Catch for the whole process |
| `SamsungScraping/Scrape_Comfy.xaml` | collects COMFY data |
| `SamsungScraping/Scrape_Foxtrot.xaml` | collects Foxtrot data |
| `SamsungScraping/Scrape_Moyo.xaml` | collects MOYO data |
| `SamsungScraping/Common_ValidateAndSave.xaml` | checks completeness and saves the collected data to Excel |
| `SamsungComparison/Main.xaml` | checks the input files, matches models, builds the two reports |

### 3.4. Main design decisions and their reasons

| Decision | Reason |
| --- | --- |
| Two projects, not one | the comparison can be re-run without crawling the sites again |
| Each shop in its own file | fixing one site's layout touches only its file; each site can be run separately; the structure is visible |
| Scraper parameters (URL, file and sheet name, folder, threshold) are passed as arguments | there are no baked-in values inside `Scrape_*` and `Common_ValidateAndSave`: the same code works for any site and any folder. The values themselves are gathered in one place, `Main.xaml`; external configuration (Assets, `Config.xlsx`) does not exist yet |
| Shared check and write in `Common_ValidateAndSave` | no code duplication |
| Completeness is checked against the counter shown by the site itself | the robot learns how many items there should be and does not save incomplete data |
| The minimum is searched only among in-stock items | the price of an item that is not available cannot be a real minimum |
| Models are matched by the factory code `SM-…` | shop titles differ, the code includes model, memory, colour and region |
| At an equal price the order `comfy.ua` > `foxtrot.com.ua` > `moyo.ua` decides | a single winner is needed; all shops with that price are still visible in the column "Магазины с мин. ценой" (shops with the minimum price) |
| Self-checks inside process 2 | the process stops itself if the row sum does not add up or an unavailable item gets into the minimum |
| Control test A–D | on real data prices are equal, so two branches of the logic do not fire by themselves; they were checked on edited copies of the files |

## 4. Process 1: SamsungScraping

The `SamsungScraping` project opens the "Samsung smartphones" section of every shop in Chrome, reads the product counter that the site itself shows, extracts the product table from all pages and saves it to Excel. It consists of the `Main.xaml` orchestrator, three scrapers `Scrape_*.xaml` and the shared workflow `Common_ValidateAndSave.xaml` (analysed in [section 5](#5-completeness-check-and-excel-writing)).

### 4.1. The Main.xaml orchestrator

`Main.xaml` does not collect data itself. It drives: prepares parameters, creates the folder and runs the three scrapers one after another with protection against failures.

```mermaid
flowchart TD
    TC["Try Catch<br/>the whole process"] --> TRY["Try"]
    TC --> CATCH["Catch System.Exception"]
    TRY --> A1["Assign: minCoverage = in_MinCoverage"]
    A1 --> A2["Assign: outputFolder = if in_OutputFolder is empty,<br/>then Documents/UiPath/output"]
    A2 --> CF["Create Folder<br/>ContinueOnError = Yes"]
    CF --> R1["Retry Scope: 2 retries, 5 s pause<br/>Invoke Workflow File: Scrape_Comfy.xaml"]
    R1 --> R2["Retry Scope<br/>Invoke Workflow File: Scrape_Foxtrot.xaml"]
    R2 --> R3["Retry Scope<br/>Invoke Workflow File: Scrape_Moyo.xaml"]
    CATCH --> L1["Log Message, Error:<br/>Критическая ошибка процесса: …"]
    L1 --> TH["Throw New Exception:<br/>Ошибка сбора данных: …"]
```

*Fig. 4.1. Structure of `Main.xaml` of the `SamsungScraping` process.*

Besides the blocks in the diagram, Studio wrapped the Try in a service Process Tracking Scope (execution tracing). It does not affect the logic. The log and exception texts are in Russian, as in the project.

**Arguments and variables**

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `in_MinCoverage` | Double | `0.95` | the minimum share of the site-declared count that must be collected |
| `in_OutputFolder` | String | empty | where to write the xlsx files; empty means `Documents/UiPath/output` |
| `minCoverage` | Double | | a copy of the argument, passed to the scrapers (variable) |
| `outputFolder` | String | | the final folder (variable) |

The expression for the folder:

```vb
If(String.IsNullOrWhiteSpace(in_OutputFolder),
   System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "UiPath", "output"),
   in_OutputFolder)
```

If the argument is empty, the default folder is used, which works the same on any computer and any OS. If it is not empty, the passed path is used: this is how the control test A–D was run on the `output_test` folder.

> **Why.** The path used to look like `/Users/<name>/Documents/UiPath/output/comfy.xlsx`: it would not work on another computer. This is what hard-coding means: a value is "baked" into the code and cannot be changed without editing the scenario.

**Three scraper calls.** Every call looks the same, only the argument values change:

| Argument | COMFY | Foxtrot | MOYO |
| --- | --- | --- | --- |
| `in_SectionUrl` | `https://comfy.ua/smartfon/brand__samsung/` | `https://www.foxtrot.com.ua/uk/shop/mobilnye_telefony_samsung.html` | `https://www.moyo.ua/ua/telecommunication/smart/samsung/` |
| `in_SheetName` | `Comfy` | `Foxtrot` | `Moyo` |
| `in_FileName` | `comfy.xlsx` | `foxtrot.xlsx` | `moyo.xlsx` |
| `in_OutputFolder` | `outputFolder` | `outputFolder` | `outputFolder` |
| `in_MinCoverage` | `minCoverage` | `minCoverage` | `minCoverage` |

> **Remember.** All shop "settings" are gathered in one place: `Main`. To add a fourth shop you need one more `Scrape_…` file and one more call with new values. This means the list of shops, URLs, file names and sheet names are set in `Main.xaml`, not read from external configuration.

**Retry Scope: retry on failure.** Retry Scope runs the nested action; if it ends with an error, it runs it again, up to the set number of retries, with a pause between attempts. In the project: 2 retries, 5 seconds pause. Failures are often random (the page did not finish loading, the network blinked), and the second attempt frequently succeeds.

> **Pitfall.** Retry Scope reacts only to an exception (an error). If a check merely writes a warning to the log, there is no retry and an incomplete result lands in the file. That is why the completeness check in `Common_ValidateAndSave` throws an error (Throw) instead of just writing Warn. Exactly this situation (an empty xlsx file with one header row) did occur during development.

Retry Scope repeats the whole `Scrape_*` file, including opening the browser. That is why the browser block has "Open = If not open, Close = Always": every attempt starts with a clean tab.

**Try Catch: what happens on a final error**

1. Scraping of some site failed, retries are exhausted.
2. The exception "rises" to the Try Catch in `Main`.
3. The Catch block writes "Критическая ошибка процесса: …" (Critical process error) to the log (level Error).
4. Then `Throw New Exception("Ошибка сбора данных: …")` throws the error further, so that the run counts as failed rather than "finished quietly".

The pattern "write to the log and rethrow" is standard practice: the error is not lost and is visible in the log.

**If one site fails, the next ones do not start.** `Main` follows the fail-fast principle: after a final error the process stops. This is a deliberate decision: process 2 requires the three files to come from one run. Files already written stay intact, because the completeness check does not let incomplete data be written, and the problematic site can be re-run separately through its `Scrape_*.xaml`.

**Order of actions in Try:** Assign (`minCoverage`) → Assign (`outputFolder`) → Create Folder (the folder is created if it does not exist; `ContinueOnError = Yes` so that an existing folder is not treated as an error) → three Retry Scopes.

> **Example.** On a new computer the folder `Documents/UiPath/output` does not exist. Create Folder creates it, and the project works without manual preparation.

Summary of the section in three sentences:

* `Main` only drives: parameters, folder, three calls.
* Each call is protected by Retry Scope, the whole process by Try Catch with logging and rethrowing the error.
* All values that depend on the shop or the computer are passed as arguments and set in one place, `Main.xaml`; there are no baked-in values inside `Scrape_*` and `Common_ValidateAndSave`. External configuration does not exist yet.

### 4.2. What each Scrape_* does

The three files are built the same way. The differences are only in the selectors (what exactly to click and read) and in small "add-ons" for Foxtrot and MOYO. The labels on the arrows show which path each shop takes: COMFY goes straight to the call of the shared workflow, Foxtrot through adding a column, MOYO through the filter and normalisation. A shop cannot skip its own steps: every shop follows only its own path.

```mermaid
flowchart TD
    CHK0["If in_MinCoverage is outside the range 0 to 1: Throw"] --> BROWSER
    subgraph BROWSER["Use Browser, Chrome: URL = in_SectionUrl, Open = If not open, Close = Always"]
        D["COMFY: Delay 5 s"] --> GT["Get Text: product counter on the site → siteCountText"]
        GT --> AS["Assign: siteCount = first number from siteCountText<br/>0 if there is no number"]
        AS --> EXT["Extract Table Data over ALL pages → ExtractedData<br/>columns: Название, Ссылка Url, Цена, Наличие"]
        EXT -- "Foxtrot" --> FX["Add Data Column «Наличие» = empty"]
        EXT -- "MOYO" --> MY["Warn log, remove rows without price,<br/>normalise «Наличие»"]
    end
    EXT -- "COMFY: no add-ons" --> INV
    FX --> INV
    MY --> INV
    INV["Invoke Workflow File: Common_ValidateAndSave<br/>completeness check and xlsx write"]
```

*Fig. 4.2. The sequence inside `Scrape_Comfy`, `Scrape_Foxtrot`, `Scrape_Moyo`.*

After the browser block comes the call of `Common_ValidateAndSave` ([section 5](#5-completeness-check-and-excel-writing)). It stands outside the browser block: by then the table is already in a variable, and the Chrome tab may close.

At the start of every `Scrape_*` there is a parameter check: if `in_MinCoverage <= 0` or `in_MinCoverage > 1`, an `ArgumentException` is thrown with the text "in_MinCoverage должен быть в диапазоне (0; 1], получено …" (must be in the range (0; 1]). The same check exists in `Common_ValidateAndSave`: this is a small remaining duplication.

**Arguments of `Scrape_*.xaml`:** `in_SectionUrl`, `in_SheetName`, `in_FileName`, `in_OutputFolder`, `in_MinCoverage`. All have direction In. Further they are passed to `Common_ValidateAndSave` together with the values the scraper computed itself (`siteCountText`, `siteCount`, `ExtractedData`).

**Use Browser (on the canvas "Chrome: …").** The block defines in which window the nested activities work.

| Property | Value | Why |
| --- | --- | --- |
| URL | `in_SectionUrl` | the section address arrives as an argument, not baked in |
| Open | If not open | if the needed tab already exists, it is used |
| Close | Always | after the work the tab is closed, and the next site starts from a clean slate |
| Browser | Chrome | the only one supported in a cross-platform project |

> **Example.** When Foxtrot was added to the `Main` chain after COMFY, a `TimeoutException` ("Timed out waiting to read data" in Extract Table Data) occurred: the Foxtrot tab was still loading or inactive. Pauses with Delay and window activation were discussed; in the final files every site works in its own tab on the scheme "open if not open / close always".

> **Pitfall.** If you accidentally press Indicate on the browser block or refresh its preview, Studio may switch it from "page" (selector `<html title=… app='chrome.exe'>`) to "application window" (`<wnd app='Google Chrome' …>`). Then you get the error "The specified element does not belong to the target application/browser". Cmd+Z once or twice helps until the URL line appears again.

**The product counter: how the robot knows how many there should be.** Before extracting data the robot reads the "N товаров" (N items) number from the page itself (Get Text) and then pulls the first number out of the text with a regular expression:

```vb
If(Regex.IsMatch(siteCountText, "\d+"),
   CInt(Regex.Match(siteCountText, "\d+").Value),
   0)
```

This turns the string "169 товаров" into the number 169. If there is no number, the result is 0, and `Common_ValidateAndSave` will later stop the process.

| Shop | Where the counter is on the page (selector) | Value on 26.11 |
| --- | --- | ---: |
| COMFY | `<webctrl tag='SPAN' class='category-controls-desktop__pagination-info-total'>` | 169 |
| Foxtrot | `<webctrl tag='STRONG' id='fitersProductsCount'>` | 109 |
| MOYO | `<webctrl tag='DIV' class='catalog_head_descr js-catalog-descr'>` (fuzzy search, waits up to 60 s) | 148 |

> **Why.** Completeness used to be checked by eye: "112 rows in the wizard, 112 on the site". Now the reference number is taken by the robot itself, and the comparison happens on every run. If a shop adds or removes a product, the reference changes together with the site, and nothing needs editing in the code.

**Extract Table Data: how the extraction works.** Extract Table Data (in Studio "Data scraping…") is a wizard activity: once you show an example table row on the page (for example, the name and price of two products), the robot finds the other similar rows itself and repeats this on every page. Inside the activity the description of columns (name, type), the row template (which page elements to treat as a "row") and the Next link are stored: the element to click to get the next portion of products. These are long XML fields `ExtractDataSettings` and `ExtractMetadata`: they are not edited by hand, they are what the wizard recorded.

| Shop | Columns from the wizard | What the code adds |
| --- | --- | --- |
| COMFY | Название, Ссылка Url, Цена, Наличие | "Ссылка на сайт" (in `Common`) |
| Foxtrot | Название, Ссылка Url, Цена | "Наличие" = empty (Add Data Column), then "Ссылка на сайт" (in `Common`) |
| MOYO | Название, Ссылка Url, Цена, Наличие | "Ссылка на сайт" (in `Common`) |

Foxtrot's listing has no "out of stock" marker, so the "Наличие" column is created empty: the same format as the others, so that process 2 reads all three files with the same code.

> **Remember.** The column order is the same in all three files: Название, Ссылка Url, Цена, Наличие, Ссылка на сайт. For Foxtrot the order comes out right only because "Наличие" is added before the call of `Common`, and "Ссылка на сайт" inside it.

**Pagination: three ways to "show more".**

| Shop | How the next products are opened | Next link (selector) |
| --- | --- | --- |
| COMFY | page numbers 1, 2, 3… and a "Forward →" button | `<webctrl tag='A' parentid='q-app' aaname=' Вперед → '>` |
| Foxtrot | a "Показати ще…" (show more) button, products load on the same page | `<webctrl tag='SPAN' parentid='show-more-products'>` |
| MOYO | a "Показати ще 24" button and page numbers | `<webctrl tag='BUTTON' type='' class='btn btn--yellow js-load-more-products' data-testid='category-load-more-button'>` |

The activity clicks the Next link while it is on the page and accumulates rows in one table `ExtractedData`.

#### The story of 144 rows on MOYO

In the first version the selector of the button had its text "Показати ще 24" baked in (field `aaname`, filter "Text" and "Anchor"). Before the seventh load the text on the button is already different ("ще 4"), the robot did not find the button and stopped: **144 rows instead of 148**. The cause was established from screenshots of the button settings and arithmetic (6 × 24 = 144); it can be checked in advance by manually pressing "Показати ще 24" six times and looking at what is written on the button.

The solution: look for the button by attributes that do not change: tag `BUTTON`, class `btn btn--yellow js-load-more-products`, attribute `data-testid='category-load-more-button'`. The anchor in the final file stayed, but it describes the structure (a SPAN with the class `btn_text`) without text.

> **Remember.** General principle: look for the navigation button by stable attributes (tag, class, `data-testid`), not by text that contains a number.

**MOYO specifics.** On the MOYO page every card has coloured circle links to the other colours of the same phone. The wizard takes them for table rows. As a result the number of "raw" rows was **258**: real products plus circles (the circles have names like "Білий", "Голубий" and no price). What `Scrape_Moyo` does after Extract Table Data:

1. **A warning to the log.** A Warn message: how many raw rows and how many without price, with a list of names and links. Without it, with 258 rows collected, the log would show "collected 147" and it would be unclear where the rest went.
2. **A price filter.** Rows with a non-empty price remain: `ExtractedData.AsEnumerable().Where(Function(r) r("Цена").ToString().Trim() <> "").CopyToDataTable()`. Result: 258 − 111 = 147 rows.
3. **Normalising "Наличие".** The wizard collects extra text into this column (price, cashback). A For Each Row loop keeps only two values: `If(CurrentRow("Наличие").ToString().Contains("закінчився"), "Товар закінчився", "")`. Result: empty means in stock, "Товар закінчився" means out of stock.

Why the site declares 148 but the file has 147: among the 111 dropped rows almost all are colour circles; in early runs there was also an old model, Galaxy Ace 3, without a price and without a code. The exact correspondence "one item = this card" was not recorded in the log. Without a price a card cannot take part in the comparison.

> **Pitfall.** `CopyToDataTable()` on an empty selection (if not a single row with a price were found) gives an obscure error. In practice it does not come to that, because the completeness check later stops the process anyway.

**COMFY and Foxtrot specifics.**

* **COMFY.** Before reading the counter there is `Delay 00:00:05`: the pause was added so that the page has time to load fully. All titles contain an `SM-…` code. Part of the cards are marked "Товар закончился" (out of stock; 54 of 169).
* **Foxtrot.** In 24 titles the code appears twice: first a short one (`SM-S942B`), then the full one in brackets (`SM-S942BZKGEUC`). That is why process 2 takes the last occurrence. One card (Galaxy A57 8/128 Lilac) has no code at all.
* **MOYO.** 8 "Refurbished" items without an `SM-…` code.

<details>
<summary>How the Extract Table Data wizard was built (for a new shop)</summary>

1. Open the first page of the section in Chrome (not `?page=3`) and press Indicate on the activity.
2. Click the name of the first product, then the second: the wizard finds the rest itself. Give the columns names (Название, Цена).
3. For the link, enable extraction of the `href` attribute (the column "Ссылка Url").
4. Set up the Next link: in the "Configure" wizard point at the "Next / Show more" button. A note should appear saying that all pages are extracted.
5. Press "Preview" (it takes longer than usual) and compare the number of rows with the number on the site.
6. Save. In Properties check that Extracted data points to `ExtractedData`.

> **Pitfall.** If the wizard shows 42 rows with 112 on the site, the "Next" button is not set up. If the wizard "intercepts" clicks while scrolling, press F2 (selection pause), scroll, press F2 again. Careful: after the pause clicks on links work, and Chrome will go to the product page; then "Cancel", refresh the page with Cmd+R and start the wizard again. The message "Could not determine the template, specify another sample element" means that the sample is chosen at a card with different markup (for example, an old model without a price): pick another sample. Rozetka was tried and set aside; the third shop became MOYO.

</details>

Summary of the section: for each site, open → read the reference counter → extract all pages → (add-ons) → pass to `Common`. Selectors of the "Next" button should rely on stable attributes. Site specifics are handled inside its own `Scrape_*`, the common logic is moved out.

## 5. Completeness check and Excel writing

`Common_ValidateAndSave.xaml` is the "smartest" piece of process 1. It answers two questions: can the collected data be trusted, and how to write it to Excel safely. It is called by each of the three scrapers.

### 5.1. Inputs

`Common_ValidateAndSave` receives 8 arguments (see also Fig. 2.1 in [section 2](#25-variables-and-arguments)):

| Argument | Type | Direction | Where from |
| --- | --- | --- | --- |
| `in_MinCoverage` | Double | In | `Main` via `Scrape_*` |
| `in_SheetName` | String | In | `Main` |
| `in_OutputFolder` | String | In | `Main` |
| `in_FileName` | String | In | `Main` |
| `in_SectionUrl` | String | In | `Main` |
| `siteCountText` | String | In | Get Text in `Scrape_*` |
| `siteCount` | Int32 | In | the regular expression result |
| `ExtractedData` | DataTable | InOut | the Extract Table Data result |

### 5.2. The algorithm step by step

```mermaid
flowchart TD
    S["Input: 8 arguments"] --> P{"in_MinCoverage in the range<br/>0 to 1?"}
    P -- "no" --> E1["Throw ArgumentException"]
    P -- "yes" --> L["Log: shop, declared on the site, collected"]
    L --> C["Add Data Column «Ссылка на сайт»<br/>the shop's home page"]
    C --> Z{"siteCount = 0?"}
    Z -- "yes" --> E2["Warn and Throw:<br/>the product counter on the site was not read"]
    Z -- "no" --> Q{"Table exists, has rows, links are unique,<br/>rows at least Floor(siteCount × in_MinCoverage)?"}
    Q -- "yes" --> W["Create New Workbook, mode Replace,<br/>and Write Range Workbook to folder/file_name"]
    Q -- "no" --> E3["Throw: collected N rows, the site declares M<br/>the file is not created and not overwritten"]
```

*Fig. 5.1. What happens inside `Common_ValidateAndSave`.*

1. **Check the parameter.** If `in_MinCoverage <= 0` or `> 1`, throw `ArgumentException`: the threshold must be a share between 0 and 1.
2. **Write the result to the log:** `Магазин: comfy.xlsx | заявлено на сайте: 169 | собрано: 169` (shop | declared on the site | collected).
3. **Add the column "Ссылка на сайт"** with the home page value: `New System.Uri(in_SectionUrl).GetLeftPart(System.UriPartial.Authority)`. From `https://comfy.ua/smartfon/brand__samsung/` you get `https://comfy.ua`; from the Foxtrot address `https://www.foxtrot.com.ua`; for MOYO `https://www.moyo.ua`.
4. **If `siteCount = 0`:** write a Warn and throw the error "the product counter on the site was not read". Without a reference, completeness cannot be checked.
5. **The main check.** The data is considered good if all four conditions hold:

| Condition | Expression | What it catches |
| --- | --- | --- |
| The table exists | `ExtractedData IsNot Nothing` | the activity returned no data at all |
| There are rows | `ExtractedData.Rows.Count > 0` | an empty page |
| No duplicates | `DefaultView.ToTable(True, "Ссылка Url").Rows.Count = Rows.Count` | pagination looped or rows got doubled |
| Sufficient completeness | `Rows.Count >= CInt(Math.Floor(siteCount * in_MinCoverage))` | the scraping broke off |

6. **The "good" branch:** Create New Workbook (mode Replace) and Write Range Workbook to `folder\file_name`.
7. **The "bad" branch:** Throw with a text like `moyo.xlsx: собрано 144 строк, на сайте заявлено 148` (collected 144 rows, the site declares 148). The file is not created and not overwritten.

### 5.3. Scenarios

| Situation | `siteCount` | Collected | Threshold (Floor ×0.95) | Result |
| --- | ---: | ---: | ---: | --- |
| COMFY, all fine | 169 | 169 | 160 | write |
| MOYO after the filter | 148 | 147 | 140 | write (147 ≥ 140) |
| Foxtrot | 109 | 109 | 103 | write |
| MOYO pagination failure (was) | 148 | 144 | 140 | write (144 ≥ 140), but the data is incomplete! |
| The scraping broke off | 148 | 100 | 140 | Throw, the file is unchanged |
| Counter not read | 0 | any | | Throw |

> **Pitfall.** The 5 % tolerance would not have noticed the old MOYO error with 144 rows (144 ≥ 140). That error was found by comparing with the declared number and fixed in the selector. The tolerance is needed for justified small differences (such as 148 → 147 because of a card without a price) and protects against big breaks, but it **does not guarantee a complete catalogue**. The honest answer to "why 95 % and not 100 %": 100 % is impossible, because on MOYO one card without a price legitimately does not get into the file. The threshold is the parameter `in_MinCoverage`, not a number in code: it can be tightened to `1.0` in one place.

For MOYO: `148 × 0.95 = 140.6`, rounding down gives 140. A result with 144 rows would pass the check, so the tolerance does not replace comparison with the declared number.

### 5.4. Why Throw and not Warn here

* Retry Scope in `Main` fires only on an exception. A warning in the log will not trigger a retry.
* The exception flies up to the Try Catch, the process honestly ends with an error, and the `output` folder keeps the last good file, not a broken one.
* Earlier the check only wrote Warn, and in one run an empty file `comfy_….xlsx` with one header row remained. That is what led to the rework.

### 5.5. Writing to Excel: Create New Workbook and Write Range Workbook

This pair of activities creates a valid `.xlsx` with exactly the needed sheet. Other ways were tried and did not fit:

| Attempt | Result | Conclusion |
| --- | --- | --- |
| Write Range Workbook straight into a new file | `FileNotFoundException`: no such file | the file must exist |
| Create File before writing | `FileFormatException`: Archive file cannot be size 0 | `.xlsx` is a ZIP archive, an empty 0-byte file does not work |
| Copy File: copy `comfy.xlsx` under a new name | works, but the file keeps an extra sheet "Comfy" with foreign data | not suitable for delivery |
| Delete Sheet | the list offered an activity for Google Sheets (GSuite) | not for a local file; the GSuite package was later removed from the project |

Important details:

* The sheet names in Create New Workbook and Write Range Workbook must match, otherwise the file ends up with two sheets. Here both come from `in_SheetName`.
* The file in Write Range is set as a resource: `LocalResource.FromPath(Path.Combine(in_OutputFolder, in_FileName))`. The Excel activities have two mutually exclusive fields: "Workbook", which accepts an already open workbook, and "File" (a path resource). The path goes into File; if you put a LocalResource into "Workbook", you get the error "Option Strict On disallows implicit conversions from ILocalResource to Workbook".
* Before a run the files must not be open in Excel or Numbers.
* Mode Replace: a re-run replaces the old file instead of appending to it.

### 5.6. What goes into Excel (a sample row)

| Название | Ссылка Url | Цена | Наличие | Ссылка на сайт |
| --- | --- | --- | --- | --- |
| Смартфон Samsung Galaxy A17 8/256Gb Black (SM-A175FZKEEUC) | `https://www.moyo.ua/ua/smartfon_samsung_galaxy_a17_8_256gb_black_sm-a175fzkeeuc_/658671.html` | 13 999 ₴ | | `https://www.moyo.ua` |

MOYO's price contains a non-breaking space (`13\xa0999 ₴`). That is not a problem: process 2 strips everything except digits from the price.

Summary of the section: the check goes in the order "parameter → log → column → reference → four conditions". Good: Create New Workbook + Write Range. Bad: Warn instead of Throw. All parameters come from outside, and inside there is not a single hard-coded shop.

## 6. Data structure (DataTable)

All data in the project lives in `DataTable` tables: first the table of one shop (`ExtractedData` in process 1), then three tables and one common table (`dtAll`) in process 2.

### 6.1. Input data of process 2: five columns

After scraping each shop gives a table with the same structure. The sheets are named `Comfy`, `Foxtrot`, `Moyo`.

| Column | What it is used for |
| --- | --- |
| `Название` (title) | extracting the model code and displaying the product |
| `Ссылка Url` (product link) | going to the specific product card |
| `Цена` (price) | cost calculation (in the file it is text like `57 199 ₴`) |
| `Наличие` (availability) | availability check |
| `Ссылка на сайт` (site link) | determining the shop by its domain |

The last column is especially important: process 2 uses it to determine the shop. The domain is normalised: the `Host` is taken from the address and the leading `www.` is removed.

| Site link | Shop in the table |
| --- | --- |
| `https://comfy.ua` | `comfy.ua` |
| `https://www.foxtrot.com.ua` | `foxtrot.com.ua` |
| `https://www.moyo.ua` | `moyo.ua` |

This value is then compared with the list `in_PriorityList` to get the shop priority.

### 6.2. How product availability is determined

The rule is single and very short:

```text
If the "Наличие" column is empty AND the price is greater than 0,
the product is considered available.
If "Наличие" contains any text, the product is unavailable.
```

This is possible because process 1 brings the availability of all shops to a common form: empty means "in stock".

| Shop | What is written in "Наличие" | Empty (in stock) | With text (not available) |
| --- | --- | ---: | ---: |
| COMFY | empty: available; `Товар закончился`: out of stock | 115 | 54 |
| Foxtrot | the field is empty in all 109 records | 109 | 0 |
| MOYO | empty: available; `Товар закінчився`: out of stock | 103 | 44 |

The numbers in the table are computed from the committed files in [`results/2026-11-26`](results/2026-11-26).

> **The key risk: Foxtrot.** In Foxtrot's listing the scraper used does not get a reliable availability marker. So all 109 Foxtrot items are treated as available. This is an implementation assumption, not a confirmation of real stock. 6 models where the minimum belongs to Foxtrot depend on it.

### 6.3. Service columns: the working table `dtAll`

Right after the three files are merged (425 rows), **13 service columns** are added to `dtAll` through Add Data Column. They are filled by three passes over the rows ([section 9](#9-comparison-algorithm-three-passes)):

| Column | Pass | Meaning |
| --- | :---: | --- |
| `Магазин` (shop) | 1 | shop domain without `www`: `comfy.ua`, `foxtrot.com.ua`, `moyo.ua` |
| `Код` (code) | 1 | the factory model code `SM-…` |
| `ЦенаЧисло` (price as number) | 1 | the price as a number (`57199`) |
| `ВНаличии` (in stock) | 1 | true if "Наличие" is empty and the price is greater than 0 |
| `Приоритет` (priority) | 1 | the shop's number in `in_PriorityList` (0, 1, 2) |
| `Магазинов` (shops count) | 2 | in how many different shops this code exists |
| `МинЦена` (min price) | 2 | the minimum price of this code among in-stock shops |
| `Лидер` (leader) | 3 | is this row the winner? |
| `Статус` (status) | 3 | the final label of the row |
| `Магазины с мин. ценой` | 3 | all shops with the minimum price, comma-separated |
| `МагВНаличии` | 3 | in how many shops the model is in stock (winners only) |
| `МагСМин` | 3 | in how many of them the price is minimal (winners only) |
| `Основание` (basis) | 3 | a text explanation of the choice (winners only) |

This is "scratch paper": after the calculation only some of the columns go into the result files.

### 6.4. Variables of process 2

| Variable | Type | What it holds |
| --- | --- | --- |
| `outputFolder` | String | the final folder (from the argument or `Documents/UiPath/output`) |
| `dtComfy`, `dtFoxtrot`, `dtMoyo` | DataTable | three tables read from files |
| `totalIn` | Int32 | the total number of input rows (425), the control number for the self-check |
| `dtAll` | DataTable | the merged table on which the three passes run |
| `dtMin` | DataTable | the result: winner rows (104) |
| `dtOther` | DataTable | the result: all other rows (321) |
| `storeCount` | Int32 | the number of shops: `in_PriorityList.Split(","c).Length` |
| `statusMin` | String | the winner status text (`МИНИМУМ`) |

### 6.5. What goes into the result files

| File | Rows | Columns |
| --- | ---: | --- |
| `Минимальная стоимость.xlsx` | 104 | `Код`, `Название`, `Цена`, `Цена, грн`, `Магазин`, `Магазины с мин. ценой`, `Основание`, `Ссылка Url`, `Ссылка на сайт` |
| `Остальные записи.xlsx` | 321 | `Статус`, `Магазин`, `Код`, `Название`, `Цена`, `Цена, грн`, `Наличие`, `Ссылка Url`, `Ссылка на сайт` |

The sheet in each file is named like the file: `Минимальная стоимость` and `Остальные записи`. The column `Цена, грн` is the numeric `ЦенаЧисло` (convenient for sorting), the column `Цена` is the original text. Winners get `Магазины с мин. ценой` and `Основание`, the others get `Статус` and `Наличие`.

## 7. Process 2: SamsungComparison

The `SamsungComparison` project lives entirely in one `Main.xaml`. It reads the three process 1 files, merges them into one table `dtAll`, classifies every row in three passes and writes two result files. This section explains the "entrance" of the process: what it checks before the calculation starts and how it assembles three tables into one. The calculation itself is analysed in sections [8](#8-matching-models-by-manufacturer-code)–[10](#10-statuses-and-the-order-of-checks).

### 7.1. Process parameters

| Argument | Type | Default | Meaning |
| --- | --- | --- | --- |
| `in_OutputFolder` | String | empty | the folder with input files and for results; empty means `Documents/UiPath/output` |
| `in_InputFiles` | String | `comfy.xlsx,foxtrot.xlsx,moyo.xlsx` | the three input files in this order (first COMFY, second Foxtrot, third MOYO) |
| `in_MaxSpreadMinutes` | Double | `30` | the allowed spread of the files' write time, minutes |
| `in_MinFileName` | String | `Минимальная стоимость.xlsx` | the name of the minimums file |
| `in_RestFileName` | String | `Остальные записи.xlsx` | the name of the other-rows file |
| `in_PriorityList` | String | `comfy.ua,foxtrot.com.ua,moyo.ua` | the shop priority order at an equal price; the number of items equals the number of shops |

The process variables are listed in [section 6.4](#64-variables-of-process-2).

> **Remember.** `storeCount = in_PriorityList.Split(","c).Length`. For a list of three domains it is 3. If a fourth domain is added to the list, "the model exists in all shops" automatically starts to mean "in all four" (provided a fourth file and its reading exist as well).

> **Pitfall.** The domains in `in_PriorityList` must exactly match what is computed from the column "Ссылка на сайт" (without `www.`): `comfy.ua`, `foxtrot.com.ua`, `moyo.ua`. If a site changes its domain, the process stops with the message "Обнаружен магазин, не указанный в списке in_PriorityList" (a shop not listed in `in_PriorityList` was found), and that is right: silently assigning "no priority" would be worse.

### 7.2. The overall scheme of the process

First the process makes sure the input is correct, and only then calculates. This technique is called a guard clause: the process does not try to calculate on incomplete or mixed-up data.

```mermaid
flowchart TD
    START["Start: outputFolder;<br/>storeCount = number of shops in in_PriorityList"] --> G1{"Gate 1:<br/>files exist and were written<br/>by one run, spread up to 30 min?"}
    G1 -- "yes" --> RD["Read Range Workbook ×3<br/>totalIn = sum of rows, 425"]
    G1 -- "no" --> T1["Throw: files not found<br/>or written by different runs"]
    RD --> G2{"Gate 2:<br/>each file has 5 columns<br/>and has rows?"}
    G2 -- "yes" --> ALL["dtAll = COMFY + Foxtrot + MOYO<br/>and 13 new columns"]
    G2 -- "no" --> T2["Throw: wrong file structure"]
    ALL --> PASSES["Passes 1–3: section 9<br/>Filters, self-checks, writing: section 10"]
```

*Fig. 7.1. Two checks at the entrance. If either fails, the process stops with a clear message.*

Everything is wrapped in a Try Catch: Catch writes "Ошибка сравнения: …" (comparison error) to the log (level Error) and rethrows, as in process 1.

The full course of the process at a glance:

```mermaid
flowchart TD
    M["SamsungComparison / Main.xaml"] --> V1["Gate 1: files exist,<br/>written by one run"]
    V1 --> RR["Read Range Workbook ×3"]
    RR --> V2["Gate 2: table structure"]
    V2 --> MG["Copy and Merge Data Table:<br/>the common table dtAll, 425 rows"]
    MG --> AC["Add Data Column ×13"]
    AC --> P1["PASS 1<br/>shop, code SM-…, price as a number,<br/>stock, priority"]
    P1 --> CH["Check: priority below 0 → Throw"]
    CH --> P2["PASS 2<br/>shops with this code,<br/>minimum price among in-stock items"]
    P2 --> P3["PASS 3<br/>leader, status, shops with the min price, basis"]
    P3 --> F["Filter Data Table ×2<br/>Keep and Remove by the condition Status = МИНИМУМ"]
    F --> MIN["dtMin<br/>winner rows"]
    F --> OTH["dtOther<br/>all other rows"]
    MIN --> SC1["Self-check 1:<br/>no out-of-stock items in dtMin"]
    OTH --> SC2["Self-check 2:<br/>dtMin + dtOther = totalIn"]
    SC1 --> SEL["Choose and order columns,<br/>ЦенаЧисло → Цена, грн"]
    SC2 --> SEL
    SEL --> W["Create New Workbook and Write Range Workbook ×2"]
    W --> O1["Минимальная стоимость.xlsx"]
    W --> O2["Остальные записи.xlsx"]
```

*Fig. 7.2. The whole course of `SamsungComparison/Main.xaml`: from the input check to writing the two files.*

### 7.3. Gate 1: the files exist and were written by one run

The condition in `If`:

```vb
in_InputFiles.Split(","c).All(Function(f) File.Exists(Path.Combine(outputFolder, f.Trim())))
AndAlso
(latest write time) - (earliest write time) in minutes <= in_MaxSpreadMinutes
```

Breakdown:

1. `in_InputFiles.Split(","c)` cuts the string by commas into an array of names.
2. `.All(Function(f) …)` checks that the condition is true for every file: the file exists.
3. `File.GetLastWriteTime(...)` gives the last write time of a file. The maximum and minimum over the three files are taken, and the difference `.TotalMinutes` must not exceed `in_MaxSpreadMinutes`.
4. `AndAlso` stops the write time from being evaluated if some file is missing (otherwise there would be an error).

> **Example.** Scraping takes about 2 minutes 17 seconds, so the write times of COMFY and MOYO differ by about 2 minutes, and the check passes (threshold 30). If files were mixed (say, COMFY from yesterday and MOYO from today), the spread would be hours, and the process would stop: comparing prices on data of different days is meaningless.

> **Why.** The assignment requires "comparison of files from one process". This check turns the requirement from an "agreement" into code. But a check by time is a heuristic: it rules out obviously old and mixed files, but does not prove a common run. For example, files re-saved by hand within half an hour would pass it.

The message on failure: "ОШИБКА: файлы (…) не найдены в … или записаны разными запусками (разброс больше 30 мин). Сначала запустите SamsungScraping." (ERROR: files not found in … or written by different runs (spread more than 30 min). Run SamsungScraping first.)

### 7.4. Reading the files

Three Read Range Workbook activities read the sheets `Comfy`, `Foxtrot`, `Moyo` into the tables `dtComfy`, `dtFoxtrot`, `dtMoyo`. The property `AddHeaders = True`: the first Excel row becomes the column names.

The file is taken from the list by number: `in_InputFiles.Split(","c)(0).Trim()`, `(1)`, `(2)`. Numbering starts from zero.

Right after reading: `totalIn = dtComfy.Rows.Count + dtFoxtrot.Rows.Count + dtMoyo.Rows.Count = 169 + 109 + 147 = 425`. This is the control number for the self-check at the end.

> **Pitfall.** The sheet names (`Comfy`, `Foxtrot`, `Moyo`) are still written in the code. If `in_SheetName` is changed in process 1, reading will break. This is a known limitation. In addition, the comparison is built for exactly three files: adding a shop will require changes in both processes.

### 7.5. Gate 2: file structure

```vb
(New String() {"Название","Ссылка Url","Цена","Наличие","Ссылка на сайт"})
.All(Function(c) dtComfy.Columns.Contains(c) AndAlso dtFoxtrot.Columns.Contains(c) AndAlso dtMoyo.Columns.Contains(c))
AndAlso dtComfy.Rows.Count > 0 AndAlso dtFoxtrot.Rows.Count > 0 AndAlso dtMoyo.Rows.Count > 0
```

It reads: all five needed columns exist in all three tables and each has at least one row. Otherwise: "Входные файлы не прошли проверку структуры…" (the input files failed the structure check).

Why: a file could have been opened and corrupted by hand, a column renamed, or process 1 could have written an empty table. Without this the check would fail later with an obscure error `Column 'Цена' does not belong to table`.

### 7.6. Merging: `dtAll`

```text
dtAll = dtComfy.Copy()
Merge Data Table: Source = dtFoxtrot, Destination = dtAll, MissingSchemaAction = Add
Merge Data Table: Source = dtMoyo,    Destination = dtAll, MissingSchemaAction = Add
```

* `Copy()` creates an independent copy: the original `dtComfy` does not change.
* Merge appends the source rows to the end of the destination. `MissingSchemaAction = Add`: if the source has a column that the destination lacks, it will be added (here the columns are the same, this is a protective setting).

Result: 425 rows, order COMFY → Foxtrot → MOYO. The rows no longer "remember" which file they came from, so the shop is computed later from the link (pass 1).

After the merge, 13 service columns are added through Add Data Column ([section 6.3](#63-service-columns-the-working-table-dtall)).

Summary of the section: process 2 calculates nothing until it makes sure the input is correct (files exist, from one run, of the needed structure). All settings (file names, order and number of shops, the time tolerance) arrive as parameters. `dtAll` is a single 425-row table on which the three passes then run.

## 8. Matching models by manufacturer code

This is one of the most important parts of the project: it decides which rows count as "the same phone".

### 8.1. Why not by title

The titles of the same phone differ between shops. Here are real titles from the committed files:

| Shop | Title |
| --- | --- |
| COMFY | Смартфон Samsung Galaxy Fold 8 16/1Tb Lavender (SM-F971BLVNSEK) |
| Foxtrot | Смартфон SAMSUNG Galaxy Fold 8 16/1TB Dual Sim Lavender (SM-F971BLVNSEK) |
| MOYO | Смартфон Samsung Galaxy Fold8 16/1Tb Lavender (SM-F971BLVNSEK) |

They differ in letter case (`SAMSUNG`), in how the volume is written (`1Tb` and `1TB`), in words (`Dual Sim`), in spaces (`Fold 8` and `Fold8`). Another example: COMFY has `Galaxy S25FE`, MOYO has `Galaxy S25 FE 5G`. If titles were compared as text, such records would not match even though it is one model. Other causes of differences: different languages, abbreviations, reordered words, extra characteristics, different formatting.

That is why the project uses the **manufacturer code**: `SM-F971BLVNSEK`. It is the same in all shops and defines the model, memory size, colour and region. The code is more robust to differences in how the title is written.

### 8.2. The regular expression

The code is extracted from the `Название` field with a regular expression:

```text
SM-[A-Z0-9]{5,}
```

| Fragment | Meaning |
| --- | --- |
| `SM-` | the mandatory start of the code |
| `[A-Z0-9]` | an uppercase Latin letter or a digit |
| `{5,}` | at least five such characters after the hyphen |

The program looks for a sequence that starts with `SM-` followed by at least five uppercase letters or digits. The same pattern is used both in `SamsungComparison/Main.xaml` and in the independent script `verification/expected.py`.

### 8.3. If a title has two codes

In 24 Foxtrot titles the code appears twice: first a short one, then the full one in brackets. In the Foxtrot title `Смартфон SAMSUNG SM-S942B Galaxy S26 … (SM-S942BZKGEUC)` the regex finds **two** fragments: `SM-S942B` and `SM-S942BZKGEUC`. The full one is needed (it includes colour and region), so the **last occurrence** is taken. COMFY and MOYO have one code, and the same rule takes it.

The expression reads from the inside out:

```vb
String.Join("", Regex.Matches(CurrentRow("Название").ToString(), "SM-[A-Z0-9]{5,}")
    .Cast(Of Match)().Select(Function(x) x.Value).Reverse().Take(1))
```

1. `Regex.Matches(..., "SM-[A-Z0-9]{5,}")` finds all fragments.
2. `.Cast(Of Match)()` converts the result to a list (a technical step).
3. `.Select(Function(x) x.Value)` takes the text of each match.
4. `.Reverse().Take(1)` reverses the list and takes the first element, that is, the last match found.
5. `String.Join("", ...)` turns the "list of one element" into a string. If nothing is found, the list is empty and the result is an empty string.

### 8.4. What the project does not do

If no code is found in the title, the program **does not try to guess the product** from similar text. Such rows get the status "Нет кода модели SM-… в названии на сайте, по коду не сопоставлялся" (no model code in the title, not matched by code) and land in `Остальные записи.xlsx`. This is a deliberate decision: it is better to show an unmatched record explicitly than to wrongly merge two different modifications of a smartphone.

The project **does not implement fuzzy matching** by title. A string-comparison library could estimate the similarity of titles, but the final solution does not use such a mechanism.

### 8.5. What came out on real data

| Indicator | Value |
| --- | ---: |
| Total input rows | 425 |
| Unique model codes | 179 |
| Codes in all 3 shops | 104 |
| Codes in two shops | 29 |
| Codes in one shop | 46 |
| Rows without a code | 9 |

The nine rows without a code are 8 refurbished items on MOYO and one Foxtrot card (Galaxy A57 8/128 Lilac) without an article number.

The models that exist in **all three** shops give 104 rows in `Минимальная стоимость.xlsx`: one per model. Models that exist in one or two shops have nothing to compare with: by the assignment only models present in all shops take part in the comparison.

## 9. Comparison algorithm: three passes

This is the densest part of the project: here the whole "mathematics" of the comparison is broken down row by row. The aim of the section is that any expression can be read and explained in plain words.

### 9.1. Why three passes

```mermaid
flowchart LR
    P1["PASS 1<br/>only the row's own data<br/>Shop, Title with Trim, Code,<br/>PriceNumber, InStock, Priority"] --> CH["Check:<br/>priority below 0 → Throw"]
    CH --> P2["PASS 2<br/>ALL rows with the same code are needed<br/>ShopCount, MinPrice"]
    P2 --> P3["PASS 3<br/>the pass 2 result is needed<br/>Leader, Status, Shops with the min price,<br/>ShopsInStock, ShopsWithMin, Basis"]
```

*Fig. 9.1. Every next pass uses the result of the previous one.*

Each pass is a separate For Each Row in Data Table loop over `dtAll`. Everything cannot be calculated in one pass:

* to know the minimum price of a model, you first need to know the price and availability of all its rows in other shops (pass 1 prepares data, pass 2 aggregates it);
* to decide who the winner is, the already calculated `МинЦена` is needed (pass 3).

> **An analogy.** First every pupil writes down their own score (pass 1), then the class teacher finds the best score in each subject (pass 2), then everyone is marked "best / not best" (pass 3).

### 9.2. Pass 1: preparing every row

**`Магазин`** (shop): the domain without `www.`:

```vb
If(String.IsNullOrWhiteSpace(CurrentRow("Ссылка на сайт").ToString()), "",
   Regex.Replace(New Uri(CurrentRow("Ссылка на сайт").ToString()).Host, "^www\.", ""))
```

`Uri.Host` of `https://www.foxtrot.com.ua` gives `www.foxtrot.com.ua`. The regex `^www\.` removes "www." only at the start. Result: `foxtrot.com.ua`. If the link is empty, the shop is an empty string.

**`Название`** (title): `CurrentRow("Название").ToString().Trim()`: trimming spaces at the edges.

**`Код`** (code): the last occurrence of `SM-[A-Z0-9]{5,}` (analysed in [section 8](#8-matching-models-by-manufacturer-code)).

**`ЦенаЧисло`** (price as a number):

```vb
If(Regex.Replace(CurrentRow("Цена").ToString(), "[^0-9]", "") = "", 0,
   CInt(Regex.Replace(CurrentRow("Цена").ToString(), "[^0-9]", "")))
```

`[^0-9]` means "everything that is not a digit". The regex removes spaces, the ₴ sign and the non-breaking space (`\xa0`) that sits in MOYO prices: `57 199 ₴` turns into `57199`. If there are no digits, the result is 0 (earlier `CInt("")` caused an error).

**`ВНаличии`** (in stock): the item is in stock if the "Наличие" column is empty and the price is positive:

```vb
String.IsNullOrWhiteSpace(CurrentRow("Наличие").ToString()) AndAlso CInt(CurrentRow("ЦенаЧисло")) > 0
```

> **Remember.** Sites express availability differently: COMFY writes "Товар закончился", MOYO "Товар закінчився", Foxtrot has no marker. In process 1 this is brought to a common form: empty means "in stock". So in process 2 the rule is short and reliable.

**`Приоритет`** (priority): the shop's number in the list:

```vb
in_PriorityList.Split(","c).Select(Function(s) s.Trim()).ToList().IndexOf(CurrentRow("Магазин").ToString())
```

`comfy.ua` = 0, `foxtrot.com.ua` = 1, `moyo.ua` = 2. The smaller the number, the higher the priority. If the shop is not in the list, `IndexOf` returns −1.

**The check after pass 1.** If `dtAll.AsEnumerable().Any(Function(r) CInt(r("Приоритет")) < 0)`, the process throws an error listing the unknown shops. This catches the situation "a shop that is not in the settings appeared in the data".

### 9.3. Pass 2: aggregates per model

**`Магазинов`** (shops count): in how many different shops this code exists:

```vb
If(CurrentRow("Код").ToString() = "", 0,
   dtAll.AsEnumerable().Where(Function(x) x("Код").ToString() = CurrentRow("Код").ToString())
        .Select(Function(x) x("Магазин").ToString()).Distinct().Count())
```

"Take all rows with the same code, get their shops, keep the unique ones, count." A code from three shops gives 3. An empty code gives 0: such rows are not matched.

**`МинЦена`** (min price): the minimum price of this code among in-stock shops:

```vb
If(CurrentRow("Код").ToString() = "", 0,
   dtAll.AsEnumerable().Where(Function(x) x("Код").ToString() = CurrentRow("Код").ToString()
                              AndAlso CBool(x("ВНаличии")) AndAlso CInt(x("ЦенаЧисло")) > 0)
        .Select(Function(x) CInt(x("ЦенаЧисло"))).DefaultIfEmpty(0).Min())
```

Rows of this code are taken, only in stock and with a positive price, prices are extracted and the minimum is chosen. `DefaultIfEmpty(0)` protects against an error: `Min()` of an empty list would throw an exception, and now when nothing is in stock the result is 0.

As a formula:

```text
MinPrice(code) = min { PriceNumber(r) : r.Code = code  AND  r.InStock = true  AND  r.PriceNumber > 0 }
If such a set is empty, MinPrice(code) = 0.
```

> **Example.** The model SM-F971BLVNSEK (Galaxy Fold 8): COMFY 98 099, "Товар закончился" (out of stock), Foxtrot 98 099 (assumption: in stock), MOYO 98 099 (in stock). `Магазинов = 3`, `МинЦена = 98 099` (Foxtrot and MOYO counted).

### 9.4. Pass 3: the decision for each row

**`Лидер`** (leader): a row is the winner if four conditions hold at once:

```text
Leader = InStock
         AND ShopCount = storeCount
         AND PriceNumber = MinPrice
         AND there is NO other row with the same code,
             in stock, with the same minimum price and with a SMALLER priority number
```

1. It is in stock.
2. The model exists in all shops.
3. Its price equals the minimum.
4. Among the shops with the same minimum price it stands first in the priority list.

Condition 4 solves the tie problem: out of three shops with an equal price exactly one becomes the "Leader".

**`Статус`** (status): a chain of six checks, the first that fires defines the status: [section 10](#10-statuses-and-the-order-of-checks).

**`Магазины с мин. ценой`** (shops with the min price): a list (comma-separated) of all shops where the model is in stock at the minimum price. Example: `comfy.ua, foxtrot.com.ua, moyo.ua`. It is needed so that the reviewer sees the tie, not only the winner.

**`МагВНаличии` and `МагСМин`:** the number of shops where the model is in stock, and the number of shops with the minimum price. Computed only for winners (0 for the others). Service columns: the "Основание" is assembled from them.

**`Основание`** (basis): a text explaining the choice, four variants:

| Condition | Text |
| --- | --- |
| In stock in only one shop | "В наличии только в одном магазине" (in stock in one shop only) |
| Exactly one shop with the minimum price | "Самая низкая цена среди магазинов в наличии" (the lowest price among in-stock shops) |
| The price is the same in all in-stock shops | "Цена одинакова во всех магазинах, где товар в наличии (N); выбран по порядку приоритета: comfy.ua > foxtrot.com.ua > moyo.ua" (the price is the same in all shops where the item is in stock (N); chosen by priority order) |
| The minimum in part of the shops | "Минимальная цена в M из N магазинов в наличии; выбран по порядку приоритета: …" (the minimum price in M of N in-stock shops; chosen by priority order) |

Three of the four variants occurred on real data: **91** times "the same in all (3)", **11** times "the same … (2)", **2** times "in one shop only". The variant "the lowest price" was verified by test A on edited files ([section 13](#13-testing-and-verification)); the fourth variant ("in part of the shops") is exercised neither by real data nor by tests A–D.

### 9.5. An example with an equal price

The model SM-S948BZVDEUC (Galaxy S26 Ultra Cobalt Violet): in all three shops 57 199 UAH, in stock everywhere.

| Shop | Price | In stock | Priority | Result |
| --- | ---: | :---: | :---: | --- |
| comfy.ua | 57 199 | yes | 0 | **winner**, status "МИНИМУМ" |
| foxtrot.com.ua | 57 199 | yes | 1 | "Цена равна минимальной, выбран другой магазин" (price equals the minimum, another shop chosen) |
| moyo.ua | 57 199 | yes | 2 | "Цена равна минимальной, выбран другой магазин" |

In `Минимальная стоимость.xlsx` there is one row for this model: the shop `comfy.ua`; `Магазины с мин. ценой` = `comfy.ua, foxtrot.com.ua, moyo.ua`; the basis "Цена одинакова во всех магазинах, где товар в наличии (3); выбран по порядку приоритета: comfy.ua > foxtrot.com.ua > moyo.ua". Both other rows are in `Остальные записи.xlsx`.

An example with different prices did not occur on real data; it was modelled by test A: at MOYO the price of `SM-A077FLVGSEK` was lowered from 8699 to 8299. The winner is `moyo.ua` with the basis "Самая низкая цена среди магазинов в наличии", COMFY and Foxtrot get the status "Дороже минимальной цены" (more expensive than the minimum).

### 9.6. Five real rows examined

| Model (code) | COMFY | Foxtrot | MOYO | Result |
| --- | --- | --- | --- | --- |
| SM-S948BZVDEUC (S26 Ultra Cobalt Violet) | 57 199, in stock | 57 199 | 57 199, in stock | Winner COMFY (priority 0); "Магазины с мин. ценой": all three |
| SM-F971BLVNSEK (Fold 8 Lavender) | 98 099, out of stock | 98 099 | 98 099 | Winner Foxtrot (higher priority than MOYO); COMFY: "Нет в наличии" |
| SM-F776BLIGSEK (Flip 8 Pink) | 50 399, out of stock | 50 399 | 50 399, out of stock | Winner Foxtrot; "В наличии только в одном магазине" |
| SM-F966BZKCSEK (Fold7 Jetblack) | 80 999, out of stock | 80 999 | 80 999 | Winner Foxtrot (above MOYO by priority); MOYO: "Цена равна минимальной, выбран другой магазин" |
| SM-S731BZKGEUC (S25FE Jetblack) | 29 999, in stock | no such model | 29 999, out of stock | The model is in 2 of 3 shops: both rows in "Остальные" with the status "Модель есть только в 2 из 3 магазинов" |

Outcome: the prices of the three shops for common models coincided, so the winner is defined by the priority order and availability, and the column "Магазины с мин. ценой" shows all shops with such a price. Branches where prices differ do not fire on real data; they were verified by the test on edited copies of the files.

### 9.7. Performance and limitations

Each expression in passes 2 and 3 scans the whole table `dtAll` for every row. For 425 rows this is about 180 thousand comparisons per expression, and process 2 finishes in 6–7 seconds. On tens of thousands of rows this approach would become slow; then grouping (`GroupBy`) or a dictionary by code is needed. For this assignment it is a deliberately chosen simplicity.

Summary of the section:

* Pass 1 prepares the row's data, pass 2 computes per model, pass 3 makes the decision.
* The model code is the last occurrence of `SM-[A-Z0-9]{5,}`; the price is digits only; in stock means "Наличие" is empty and the price is above 0.
* The winner: in stock, the model in all shops, the minimum price, first by priority.

## 10. Statuses and the order of checks

The final stage of process 2: from the working table `dtAll` produce two result files and make sure nothing is lost.

### 10.1. A chain of six checks

The status of a row is defined by nested `If` statements strictly in this order. The first condition that fires decides everything, the rest are not checked.

```mermaid
flowchart TD
    A["Row of dtAll"] --> C1{"1. Is there a code SM-…?"}
    C1 -- "no" --> S1["Нет кода модели SM-… в названии на сайте,<br/>по коду не сопоставлялся<br/>9 rows"]
    C1 -- "yes" --> C2{"2. ShopCount equals the number of shops?"}
    C2 -- "no" --> S2["Модель есть только в N из 3 магазинов<br/>58 + 46 rows"]
    C2 -- "yes" --> C3{"3. MinPrice equals 0?<br/>not in stock anywhere"}
    C3 -- "yes" --> S3["Нет в наличии ни в одном магазине<br/>0 rows"]
    C3 -- "no" --> C4{"4. Is this row in stock?"}
    C4 -- "no" --> S4["Нет в наличии<br/>15 rows"]
    C4 -- "yes" --> C5{"5. Is the price above MinPrice?"}
    C5 -- "yes" --> S5["Дороже минимальной цены<br/>0 rows"]
    C5 -- "no" --> C6{"6. Leader?"}
    C6 -- "yes" --> S6["МИНИМУМ<br/>104 rows"]
    C6 -- "no" --> S7["Цена равна минимальной, выбран другой магазин<br/>193 rows"]
```

*Fig. 10.1. The order in which the status is assigned.*

| № | Condition | Status (Russian, as in the files) | Rows on real data |
| :---: | --- | --- | ---: |
| 1 | the row has no `SM-…` code | Нет кода модели SM-… в названии на сайте, по коду не сопоставлялся (no model code in the title, not matched by code) | 9 |
| 2 | `Магазинов` is less than the number of shops | Модель есть только в N из 3 магазинов (the model exists in only N of 3 shops) | 58 (in 2 of 3) + 46 (in 1 of 3) |
| 3 | `МинЦена = 0` (not in stock anywhere) | Нет в наличии ни в одном магазине (out of stock in every shop) | 0 |
| 4 | this row is not in stock | Нет в наличии (out of stock) | 15 |
| 5 | the price is above `МинЦена` | Дороже минимальной цены (more expensive than the minimum) | 0 |
| 6a | `Лидер = true` | МИНИМУМ (MINIMUM) | 104 |
| 6b | otherwise | Цена равна минимальной, выбран другой магазин (price equals the minimum, another shop chosen) | 193 |
| | **Total** | | **425** |

**The order matters.** A row without a code gets status 1 and does not reach the price check. A row of a model that exists in only two shops gets status 2 even if it has the minimum price: by the assignment only models present in all shops take part in the comparison.

> **Remember.** Each of the 425 rows gets exactly one status. That is why in the end "minimum + the rest = input" (104 + 321 = 425).

What the "0 rows" statuses mean: on real data the prices in all shops for common models coincided, so "Дороже минимальной цены" and "Нет в наличии ни в одном магазине" never fired. These branches are verified by test A–D ([section 13](#13-testing-and-verification)).

### 10.2. The split with two Filter Data Table activities

The winner status is kept in the variable `statusMin = "МИНИМУМ"`. Two Filter Data Table activities split `dtAll`:

| Output | Mode | Condition |
| --- | --- | --- |
| `dtMin` | Keep | `Статус = statusMin` |
| `dtOther` | Remove | `Статус = statusMin` |

Two selections by the same condition, but "keep" and "remove": they complement each other without overlaps and gaps.

> **Why.** Earlier a separate condition was used for the "rest". Now "the rest" is defined as "everything that is not the minimum", so a row cannot be lost.

### 10.3. Two self-checks before writing

| Check | Trigger condition | Message |
| --- | --- | --- |
| 1. No unavailable item got into the minimum | `dtMin` has a row with a non-empty "Наличие" | Ошибка самопроверки: в таблицу минимальных цен попал товар без наличия! (self-check error: an item without stock got into the minimum table) |
| 2. Control sum | `dtMin.Rows.Count + dtOther.Rows.Count <> totalIn` | Ошибка самопроверки: сумма строк в итоговых таблицах (…) не равна числу входных (…) (self-check error: the sum of rows in the result tables does not equal the number of input rows) |

Both throw an exception **before** the files are created. So a wrong result will not be written to disk.

### 10.4. Columns of the result files

The working columns (`ЦенаЧисло`, `ВНаличии`, `Приоритет`, `Магазинов`, `МинЦена`, `Лидер` and others) are not needed by the user. The choice and order of columns is done by `DefaultView.ToTable(False, ...)`, then the column `ЦенаЧисло` is renamed to "Цена, грн" with the assignment `dtMin.Columns("ЦенаЧисло").ColumnName = "Цена, грн"`.

| File | Columns in order |
| --- | --- |
| `Минимальная стоимость.xlsx` (sheet "Минимальная стоимость") | Код, Название, Цена, Цена, грн, Магазин, Магазины с мин. ценой, Основание, Ссылка Url, Ссылка на сайт |
| `Остальные записи.xlsx` (sheet "Остальные записи") | Статус, Магазин, Код, Название, Цена, Цена, грн, Наличие, Ссылка Url, Ссылка на сайт |

"Цена" is the original site text (`57 199 ₴`), "Цена, грн" is the number (`57199`) for checking and sorting.

### 10.5. Writing and the final log

1. Create New Workbook (Replace) for each of the two files, the sheet is named like the file.
2. Write Range Workbook writes the tables starting from cell A1.
3. Log Message: `Всего входных: 425 | Минимум: 104 | Остальные: 321 | Сумма: 425` (total input | minimum | other | sum).

The Finally block is empty. Errors are handled by Catch: it writes "Ошибка сравнения: …" and rethrows.

### 10.6. How each requirement of the assignment is met

| Requirement | How it is ensured |
| --- | --- |
| "The same models in all three files" | `Магазинов = storeCount` (pass 2 and status 2) |
| "Compare prices" | `МинЦена` over in-stock items |
| "Find the minimum" | `Лидер` and the status МИНИМУМ |
| "Remaining rows" | everything that is not МИНИМУМ, with a detailed "Статус" giving the reason |
| "Files from one process" | Gate 1: a write-time spread of at most 30 minutes (a heuristic) |

### 10.7. Assumptions and agreements

| Assumption | Where it is reflected | Effect |
| --- | --- | --- |
| Foxtrot does not show availability in the listing, all its 109 items are treated as in stock | this assumption is named in the cover e-mail and in this README | it influenced the 6 winner rows of Foxtrot: for two of them it is the only one in stock, for the other four the Foxtrot and MOYO prices are equal and COMFY is out of stock |
| An item without a price is considered unavailable | `ВНаличии` requires a price above 0 | a row without a price cannot be an offer |
| Model = the `SM-…` code; the same models are searched by it | pass 1 | shop titles differ |
| No code: cannot be matched, the row goes to "Остальные" with its own status | status 1 | 9 items: 8 Refurbished on MOYO and 1 on Foxtrot |
| At an equal price the shop higher in `in_PriorityList` wins | `Лидер` | all shops with the minimum price are still listed in a separate column |
| "In stock" is determined from the listing text (empty = available) | process 1 | availability inside the product card was not checked |

> **Why Foxtrot won for 6 models.** For two models (SM-F776BLIGSEK and SM-F966BZSBSEK) it is the only one in stock. For four, the Foxtrot price coincided with the MOYO price and Foxtrot has the higher priority (COMFY is not in stock for those models). All of this depends on the assumption "all Foxtrot items are in stock".

## 11. Actual results

The data was collected on 26 November 2026 and saved in [`results/2026-11-26`](results/2026-11-26). All numbers below are computed from these files.

### 11.1. The main numbers

| Indicator | Value |
| --- | ---: |
| Total input rows | **425** |
| Minimum prices (`Минимальная стоимость.xlsx`) | **104** |
| Other rows (`Остальные записи.xlsx`) | **321** |
| Control: 104 + 321 | 425, all input rows are distributed between the two output files |

### 11.2. By shop

| Shop | Declared on the site | Saved | Out of stock | In stock |
| --- | ---: | ---: | ---: | ---: |
| COMFY | 169 | 169 | 54 | 115 |
| Foxtrot | 109 | 109 | 0* | 109 |
| MOYO | 148 | 147 | 44 | 103 |
| **Total** | 426 | **425** | **98** | 327 |

\* In Foxtrot the availability marker is not extracted, so all 109 rows are treated as available.

At MOYO the file has one row fewer than the site declares: one card without a price does not get into the export (see [section 4.2](#42-what-each-scrape_-does)). The completeness tolerance of 95 % lets such a difference pass.

Winners by minimum price: **COMFY 98 rows, Foxtrot 6 rows**, MOYO 0. At an equal price the winner is defined by the priority order (COMFY is the highest), so MOYO does not win: on real data the in-stock prices of all common models are identical (most likely the manufacturer's recommended prices, but that is an assumption and the data does not prove it).

### 11.3. Models

| Indicator | Value |
| --- | ---: |
| Unique model codes | 179 |
| Codes in all 3 shops | 104 |
| Codes in two shops | 29 |
| Codes in one shop | 46 |
| Rows without a code | 9 |

All 104 models that exist in three shops have at least one in-stock offer, so each of them gave one row in `Минимальная стоимость.xlsx`. There are no models that are out of stock in every shop: that is why the status "Нет в наличии ни в одном магазине" equals zero on real data.

### 11.4. Distribution of rows by status

| Status / category | Rows | File |
| --- | ---: | --- |
| МИНИМУМ (winner) | 104 | `Минимальная стоимость.xlsx` |
| Цена равна минимальной, выбран другой магазин (price equals the minimum, another shop chosen) | 193 | `Остальные записи.xlsx` |
| Модель есть только в 2 из 3 магазинов (model in only 2 of 3 shops) | 58 | `Остальные записи.xlsx` |
| Модель есть только в 1 из 3 магазинов (model in only 1 of 3 shops) | 46 | `Остальные записи.xlsx` |
| Нет в наличии (out of stock) | 15 | `Остальные записи.xlsx` |
| Нет кода модели SM-… в названии на сайте, по коду не сопоставлялся (no model code in the title, not matched) | 9 | `Остальные записи.xlsx` |
| Нет в наличии ни в одном магазине (out of stock in every shop) | 0 | |
| Дороже минимальной цены (more expensive than the minimum) | 0 | |
| **Total** | **425** | |

In the minimum-price file the column "Основание" (basis) explains the choice: for 91 models the price is identical in three shops, for 11 in two shops, and for 2 the item is in stock in one shop only.

### 11.5. Sample rows from `Минимальная стоимость.xlsx`

| Code | Title | Price, UAH | Shop |
| --- | --- | ---: | --- |
| SM-S948BZVDEUC | Смартфон Samsung Galaxy S26 Ultra 12/256Gb Cobalt Violet (SM-S948BZVDEUC) | 57199 | comfy.ua |
| SM-A276BZKBEUC | Смартфон Samsung Galaxy A27 5G 6/128Gb Black (SM-A276BZKBEUC) | 14399 | comfy.ua |
| SM-A576BDBDEUC | Смартфон Samsung Galaxy A57 8/256Gb Awesome Navy (SM-A576BDBDEUC) | 25399 | comfy.ua |
| SM-F776BLIGSEK | Смартфон SAMSUNG SM-F776B Galaxy Flip 8 12/256Gb Dual Sim Pink (SM-F776BLIGSEK) | 50399 | foxtrot.com.ua |

### 11.6. The run log

The process 1 log (real run):

```text
[Информация] Выполнение SamsungScraping начато
[Информация] Магазин: comfy.xlsx | заявлено на сайте: 169 | собрано: 169
[Информация] Магазин: foxtrot.xlsx | заявлено на сайте: 109 | собрано: 109
[Предупреждение] MOYO: сырых строк 258, без цены: 111 -> … (list of titles and links)
[Информация] Магазин: moyo.xlsx | заявлено на сайте: 148 | собрано: 147
[Информация] Выполнение SamsungScraping завершено in: 00:02:17
```

The process 2 log:

```text
[Информация] Выполнение SamsungComparison начато
[Информация] Всего входных: 425 | Минимум: 104 | Остальные: 321 | Сумма: 425
[Информация] Выполнение SamsungComparison завершено in: 00:00:06
```

The full log (in a shortened form, without the technical package-restore lines): [`docs/run_log.txt`](docs/run_log.txt).

## 12. Project evolution: before and after

The solution went through several iterations. The table records what changed and why: it shows the path from the first working version to the final one.

| Area | Before (early versions) | After (final) |
| --- | --- | --- |
| Values in code | Paths like `/Users/<name>/…`, URLs and file names inside activities | Arguments `in_SectionUrl`, `in_SheetName`, `in_FileName`, `in_OutputFolder`, `in_MinCoverage`; the folder is built from "Documents" via `Environment.GetFolderPath` |
| Code duplication | Every `Scrape_*` had its own check and write block | One `Common_ValidateAndSave`, three calls |
| Scraping resilience | Only "Continue on error = No" | Retry Scope (2 retries, 5 s pause) per site, Try Catch for the whole process, Throw on incomplete data |
| Completeness | Manual check "112 in the wizard, 112 on the site" | The robot reads the product counter on the site and requires at least 95 %, links must be unique |
| "Ссылка на сайт" (site link) | The value was typed manually in every file | Computed from `in_SectionUrl`: `New System.Uri(...).GetLeftPart(UriPartial.Authority)` |
| The "Next" button on MOYO | The text "Показати ще 24" baked into the selector, scraping stopped at 144 | The selector uses stable attributes (tag, class, `data-testid`) |
| MOYO log | Rows without a price were silently dropped | A warning is written to the log: how many "raw" rows and how many without a price |
| The "Магазин" (shop) column | Added manually ("COMFY", "Foxtrot", "MOYO") | Taken from the domain of the "Ссылка на сайт" column |
| Priority and number of shops | The list is baked in, the number 3 in expressions | Parameter `in_PriorityList`, the number of shops equals the list length |
| Input files | Files were read by fixed names | Parameter `in_InputFiles` (order: comfy, foxtrot, moyo) |
| Input check | Only "the file exists" | Files exist, written by one run (at most `in_MaxSpreadMinutes` = 30 min), 5 columns and rows are present |
| The "in stock" rule | A regex tried to catch the words "закончил/закінчил", but "закінчився" did not match, and 41 unavailable MOYO items counted as available | A simple reliable rule: "Наличие" is empty and the price is above 0 |
| Price parsing | `CInt` failed on an empty price | An empty price gives 0 |
| Result files | 6 columns in the minimum file | 9 columns: added the numeric "Цена, грн", "Основание", "Ссылка на сайт" |
| Creating Excel | Tried Copy File (extra sheet "Comfy"), Create File (empty 0-byte file), Delete Sheet (for Google Sheets) | Create New Workbook + Write Range Workbook: one sheet, nothing extra |
| Result verification | Only a line in the log | Plus two self-checks with Throw, the independent script `expected.py`, test A–D |
| Delivery | Projects only | README, run log, test protocol, a results folder; without the `.local` cache, `__MACOSX`, `venv` |
| Packages | Project 2 still had GSuite and a preview version of Excel | GSuite removed, Excel 3.7.2 in both projects |

### The two most instructive stories

**1. The regex of the "smart" availability check.** The first version defined "out of stock" with a regular expression over words like "закончил/закінчил". The word "закінчився" (the Ukrainian form on MOYO) did not get into the pattern, and 41 unavailable MOYO items counted as available. The solution: drop the "smart" rule in favour of a simple and verifiable one: in process 1 availability is normalised to empty/text, and in process 2 an item is available if "Наличие" is empty and the price is above 0. This decision was then checked on data.

**2. Scraping stopped at 144 rows.** On MOYO the button "Показати ще 24" was recorded in the selector together with the number in its text. Before the seventh load the text is different, the button was not found, and scraping stopped at 144 rows instead of 148. The error was found by comparing what was collected with the number on the site. That led to the automatic completeness check against the site counter and to selectors by stable attributes ([section 4.2](#42-what-each-scrape_-does)).

> **Remember.** Both stories teach one thing: a "smart" rule that cannot be checked on real data is worse than a simple one that can. And any automation is worth checking against an independent reference (the site counter, a re-computation by other code).

## 13. Testing and verification

A process that works on real data is not yet a correct process. This section answers the questions: which checks were done, why test A–D was needed and where the limits of the verification are.

### 13.1. The problem: part of the logic does not fire on real data

On real data (26.11.2026) the prices in all three shops for common models coincided. So two statuses came out as zero:

* "Дороже минимальной цены" (more expensive than the minimum): 0 rows;
* "Нет в наличии ни в одном магазине" (out of stock in every shop): 0 rows.

If a code branch has never executed, its correctness is confirmed by nothing: it may contain an error while the result looks perfect. Such logic needs specially prepared data.

> **Remember.** Test A–D creates situations that are absent from real data and checks that the process behaves as it should.

### 13.2. Three layers of checks

| Layer | What it checks | When |
| --- | --- | --- |
| Built-in self-checks ([section 10.3](#103-two-self-checks-before-writing)) | an unavailable item is not in the minimum; the row sum equals the input | on every run |
| Independent re-computation `expected.py` | the totals and statuses match a Python calculation by the same rules | after a run on real data and on test data |
| Control test A–D | the branches that do not fire on real data | once, on copies of files |

### 13.3. `expected.py`: the independent check

A Python script (library `openpyxl`) repeats the rules separately from UiPath:

1. Reads the three xlsx files from the results folder (a command-line argument or `results/2026-11-26`).
2. For each row finds the code `SM-[A-Z0-9]{5,}` (the last occurrence), the price as a number, availability (empty = in stock).
3. Classifies rows by the same steps: no code → the model is not in all shops → not in stock anywhere → not in stock → more expensive than the minimum → "МИНИМУМ" or "chosen another" (the leader is the minimal priority among shops with the minimum price).
4. Prints a summary: `Всего входных | Минимум | Остальные` and the number of rows for each status.
5. Checks the suitability of codes for the test (for each of the four codes prints prices and availability in the three shops).
6. Builds in memory a copy of the data with the A–D edits and prints the expected summary for the test.

The idea: the UiPath result is compared with the result of other code written in another language. If both agree, the probability that both are wrong in the same way is small.

> **Limitations of the check.** `expected.py` implements the same rules as the process. It reliably catches implementation errors (typos, a wrong order of conditions), but not errors of understanding the task: if the very formulation of a rule is wrong, both implementations will be wrong the same way. In addition, the script recomputes the input data and prints a summary, but **does not compare line by line** the output Excel files with the calculation: the summary has to be matched with the UiPath log manually. Automatic line-by-line comparison is listed in [possible improvements](#15-limitations-and-possible-improvements).

The result on real data: `Всего входных: 425 | Минимум: 104 | Остальные: 321`, which matches the UiPath log. During preparation the final xlsx files were additionally recomputed with a separate script: 425 / 104 / 321, with COMFY 98 and Foxtrot 6 among the winners.

Running (from the project folder, where `SamsungPriceAutomation.uipx` lies):

```bash
python -m venv .venv
.venv/bin/pip install -r verification/requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python verification/expected.py                    # Windows: .venv\Scripts\python
```

To check another folder, pass the path: `python verification/expected.py path/to/folder`.

### 13.4. Test A–D: four edits

The test was run on copies of the input files (the working files were not touched). In the repository the copy lies in [`results/test-A-D`](results/test-A-D). Run parameters: `in_OutputFolder` = the copy's folder, `in_MaxSpreadMinutes = 30`.

| Test | File and edit | Which branch it checks | Expected |
| --- | --- | --- | --- |
| A | `moyo.xlsx`: the price of SM-A077FLVGSEK changed to 8299 (was 8699) | "Дороже минимальной цены" and the choice of a different winner | Winner MOYO (8299), basis "Самая низкая цена среди магазинов в наличии"; COMFY and Foxtrot get "Дороже минимальной цены" |
| B | `foxtrot.xlsx`: for SM-A077FZGGSEK "Наличие" = "Товар закончился" | exclusion of an unavailable item, the list of shops with the minimum | Winner COMFY; "Магазины с мин. ценой" = comfy.ua, moyo.ua; Foxtrot "Нет в наличии" |
| C | `comfy.xlsx`: the code removed from the title of SM-A077FZKGSEK | a row without a code | COMFY "Нет кода модели…"; the model disappears from the minimum (the two other shops now have it "in 2 of 3") |
| D | all three files: SM-A085FDBGSEK marked "Товар закончился" | "Нет в наличии ни в одном магазине" | Three rows with this status; the model is not in the minimum |

**Expected and actual.** The expectation was computed by `expected.py` before the run; the actual values are the UiPath log and the files in `results/test-A-D`.

| Indicator | Real data | After edits A–D (expected = actual) |
| --- | ---: | ---: |
| Total input | 425 | 425 |
| МИНИМУМ | 104 | 102 (models C and D dropped out) |
| Other | 321 | 323 |
| Price equals the minimum, another chosen | 193 | 186 |
| Model only in 2 of 3 | 58 | 60 |
| Model only in 1 of 3 | 46 | 46 |
| Out of stock | 15 | 16 |
| No model code | 9 | 10 |
| Out of stock in every shop | 0 | 3 |
| More expensive than the minimum | 0 | 2 |

The UiPath log on the test data: `Всего входных: 425 | Минимум: 102 | Остальные: 323 | Сумма: 425`, time 5–6 seconds. It matched `expected.py` for all statuses. Protocol: [`docs/test_protocol.txt`](docs/test_protocol.txt).

> **Example: how to read the arithmetic.** Test C removes the code at COMFY: the two remaining rows of this model (Foxtrot, MOYO) get "Модель есть только в 2 из 3" (+2), and the COMFY row gets "Нет кода" (+1). Test D adds 3 rows "Нет в наличии ни в одном". Test A adds 2 rows "Дороже минимальной цены". The minimum decreased by 2: models C and D no longer win, while A and B kept their winners.

**How to repeat test A–D.** Copy `results/test-A-D` into another folder (so as not to change the committed files), then run `SamsungComparison/Main.xaml`, setting `in_OutputFolder` = the path of the copy. The write-time check (Gate 1) will pass, because freshly copied files have matching write times.

### 13.5. What else was checked during the work

* The number of rows of each site is compared with the number the site itself shows (log: `заявлено на сайте: 169 | собрано: 169`, 109/109, 148/147).
* In "Остальные записи" every row has a readable reason (the status), and the minimum has a "Основание".
* Run time: scraping 2 min 17 s, comparison 6–7 s.
* On a re-run the files are overwritten (Create New Workbook with mode Replace), not appended to.

### 13.6. What was not checked

| Not checked | Comment |
| --- | --- |
| A run on Windows and in other Studio versions | the project was created in Studio 2026.0.204 (Preview) on macOS; the cover e-mail says so |
| Operation in Orchestrator, under a scheduler | runs were started manually from Studio |
| Automatic UiPath tests (Test Cases) | the package `UiPath.Testing.Activities` is connected, but no test cases were created |
| Resilience to layout changes | selectors are tied to the current markup |
| Correctness of "availability" inside the product card | availability is determined from the listing |
| The basis "Минимальная цена в M из N магазинов в наличии" | this variant did not occur even once on real data or in tests A–D (the three other variants occurred) |

## 14. Running the project

### 14.1. Requirements

| What is needed | Details |
| --- | --- |
| Computer | A Mac with Apple silicon (M1 or newer), macOS 14 Sonoma or newer, at least 8 GB of free space. These are UiPath's requirements for Studio on macOS; Intel Macs are not supported ([UiPath documentation](https://docs.uipath.com/studio/standalone/latest/user-guide/studio-on-macos)) |
| UiPath Studio | **2026.0.204** (STS, Preview), Community licence. Studio on macOS has the status Public Preview, and UiPath does not recommend Preview for production. UiPath Assistant is installed together with Studio |
| Project type | cross-platform (Portable). Only such projects open on macOS; in an older Studio version the project may not open |
| UI Automation package | `UiPath.UIAutomation.Activities` version 26.10 or newer (26.10.x in the projects); versions are pinned in the `project.json` of each project |
| Browser | Google Chrome with the UiPath extension: Studio → Tools → UiPath Extensions → Chrome. Installation can be checked at `chrome://extensions` |
| macOS permissions | on the first element indication macOS will ask for access for UiPath UIAutomation: enable it in System Settings → Privacy & Security and repeat the action |
| Excel | not needed: the Workbook activities work with the file directly. Excel add-ins are unavailable in Studio on macOS, and the project does not need them |
| Network | the internet and access to the three shop sites |
| Python (optional) | 3.8+ and `openpyxl==3.1.5` only for the verification script |

If the package `UiPath.Excel.Activities` is not found, Studio lacks a package feed: Manage Packages (⌃⌘P) → Settings → Sources → add a feed.

### 14.2. What to run and in what order

| Step | Project and file | What happens | Time | Result |
| :---: | --- | --- | --- | --- |
| 1 | `SamsungScraping/Main.xaml` | the robot opens three sites in turn, collects tables, checks completeness, saves Excel | about 2–3 minutes (00:02:17 in the log) | `comfy.xlsx`, `foxtrot.xlsx`, `moyo.xlsx` |
| 2 | `SamsungComparison/Main.xaml` | the process reads three files, calculates, writes two result files | 6–7 seconds | `Минимальная стоимость.xlsx`, `Остальные записи.xlsx` |

**The order matters:** process 2 reads the files that process 1 creates, and requires them to be written within 30 minutes of each other.

How to run in Studio:

1. Open `SamsungPriceAutomation.uipx` in UiPath Studio.
2. In the Explorer select the project **SamsungScraping** and open `Main.xaml`.
3. Run the file: per the UiPath documentation for macOS, Debug File is ⌥⌘R, Run File is ⌃⌥⌘R (or the Debug/Run buttons on the ribbon). Do not touch the browser for about 2–3 minutes: Chrome opens the site tabs by itself.
4. Wait for the line `Выполнение SamsungScraping завершено` in the Output panel and make sure that for every shop "declared on the site" and "collected" match within the tolerance.
5. Open the project **SamsungComparison**, its `Main.xaml`, run it the same way. A few seconds later the two result files appear, and the log shows the line `Всего входных: … | Минимум: … | Остальные: … | Сумма: …`. There is one success condition: `Минимум + Остальные` equals `Всего входных`.

Pre-run checklist:

* [ ] Chrome with the UiPath extension is running.
* [ ] The xlsx files are closed in Excel and Numbers.
* [ ] The needed URLs are set in the process 1 `Main` (or left as default).
* [ ] The Error list window is empty.
* [ ] Process 1 first, then process 2 (within 30 minutes).
* [ ] After the run: "declared / collected" match (within the tolerance), `Сумма` equals `Всего входных`.

### 14.3. Where the files are saved and how to change it

By default the files are saved to `Documents/UiPath/output` of the current user (on macOS this is `~/Documents/UiPath/output`), no paths need editing. The folder is built from "Documents" through `Environment.GetFolderPath`, so it works on any computer. To use another folder, set the same `in_OutputFolder` in both processes. For the control test the value of `in_OutputFolder` was set in the arguments panel of `Main.xaml` (Data Manager → Arguments), and cleared after the test.

### 14.4. Process arguments

**`SamsungScraping/Main.xaml`**

| Argument | Default | Meaning |
| --- | --- | --- |
| `in_MinCoverage` | `0.95` | the minimum share of the site-declared item count that must be collected |
| `in_OutputFolder` | empty | empty means `Documents/UiPath/output` |

**`SamsungComparison/Main.xaml`**

| Argument | Default | Meaning |
| --- | --- | --- |
| `in_OutputFolder` | empty | the folder with input and result files, empty means `Documents/UiPath/output` |
| `in_InputFiles` | `comfy.xlsx,foxtrot.xlsx,moyo.xlsx` | the names of the input files, strictly in this order |
| `in_MaxSpreadMinutes` | `30` | the allowed spread of the input files' write time, minutes |
| `in_PriorityList` | `comfy.ua,foxtrot.com.ua,moyo.ua` | shop priority at an equal price |
| `in_MinFileName` | `Минимальная стоимость.xlsx` | the name of the minimum-price file |
| `in_RestFileName` | `Остальные записи.xlsx` | the name of the other-rows file |

The arguments of the auxiliary files (`Scrape_*.xaml`, `Common_ValidateAndSave.xaml`) are described in [sections 4](#42-what-each-scrape_-does) and [5](#51-inputs).

### 14.5. Expected output

The log of the real run is given in [section 11.6](#116-the-run-log). Numbers on live sites will differ: prices, availability and item counts change.

### 14.6. Error diagnostics

**The diagnostic algorithm.**

1. Read the error message in full: it names the activity and the cause.
2. Open the Call Stack: it shows which file and which activity failed.
3. Look at "Locals": the values of arguments and variables at the moment of the failure.
4. Reproduce on a minimal piece (disable the other activities, run only the problematic one).
5. Fix the cause, not the symptom (for example, fix the selector instead of adding Continue On Error).

**Messages of the project itself:**

| Message (Russian, as in the log) | Cause | What to do |
| --- | --- | --- |
| `…: собрано N строк, на сайте заявлено M` (collected N rows, the site declares M) | less than `in_MinCoverage` of the declared count was collected | the site may have changed its markup or the page did not finish loading; close extra tabs, run again; if it repeats, update the selectors in the Object Repository. The previous Excel file is untouched |
| `…: счётчик товаров на сайте не прочитан («…»), полнота сбора не проверена` (the product counter was not read) | the element with the counter was not found or contains no number | make sure the right shop section is open, update the counter selector if needed |
| `in_MinCoverage должен быть в диапазоне (0; 1], получено …` (must be in the range (0; 1]) | a wrong parameter | set a number from 0 (exclusive) to 1 (inclusive) |
| `Критическая ошибка процесса: …`, then `Ошибка сбора данных: …` (from the `Main.xaml` of process 1) | an error that survived two retries | read the cause after the colon and in the Output panel; the site can be re-run separately through its `Scrape_*.xaml` |
| `ОШИБКА: файлы (…) не найдены в … или записаны разными запусками (разброс больше N мин). Сначала запустите SamsungScraping.` | process 2 did not find the three files, or they were created at different times | run process 1 completely first; check that `in_OutputFolder` is the same in both processes |
| `Входные файлы не прошли проверку структуры: …` (input files failed the structure check) | a needed column is missing, the table is empty, or the order of names in `in_InputFiles` is wrong | do not edit the structure of process 1 files by hand; run process 1 again |
| `Обнаружен магазин, не указанный в списке in_PriorityList (…)` (a shop not listed in `in_PriorityList`) | a domain in the data did not match the setting (the domain changed, an extra `www`) | bring `in_PriorityList` in line with the real domains |
| `Ошибка самопроверки: в таблицу минимальных цен попал товар без наличия!` (self-check error: an out-of-stock item got into the minimum table) | the logic of `ВНаличии` or `МинЦена` is broken | look in passes 1–2 |
| `Ошибка самопроверки: сумма строк в итоговых таблицах (…) не равна числу входных (…)` (self-check error: the row sum does not match) | a row was lost or doubled by the filters | check the Keep and Remove filters |
| `Ошибка сравнения: …` (comparison error) | any error inside the Try of process 2 | find the activity from the text; see the stack |
| An Excel file is not overwritten or the process does not start | the file is open in Excel or Numbers | close the files from the output folder and run again |

<details>
<summary>Scraping (process 1): symptoms during development</summary>

| Symptom | Cause | Solution |
| --- | --- | --- |
| "The specified element does not belong to the target application/browser" | the browser block switched from "page" to "application window" | Cmd+Z once or twice until the URL line appears again |
| `TimeoutException` ("Timed out waiting to read data") in Extract Table Data | the page did not load or the tab is not the right one | a separate block for each site: "open if not open / close always"; Delay if needed |
| The wizard shows 42 rows instead of 112 | the "Next" button is not configured | configure the Next link in the wizard |
| "Could not determine the template, specify another sample element" | the sample is taken from a card with different markup | choose other samples |
| 144 instead of 148 on MOYO | the text "Показати ще 24" is baked into the button selector | a selector by tag, class and `data-testid` |
| 258 rows on MOYO, 111 of them without a price | the wizard took the colour circles for rows | a filter by non-empty price and a Warn to the log |
| Extra text (price, cashback) in the MOYO "Наличие" column | the wizard captured neighbouring elements | a normalisation loop: empty or "Товар закінчився" |
| The process 1 xlsx file is empty (one header row) | earlier the completeness check only wrote Warn | Throw instead of Warn; write only after the check |
| A failure in `Common_ValidateAndSave` on Get Text "169 товаров" while scraping Foxtrot | when extracting "Extract as Workflow" into the common file, extra activities came along (reading the COMFY counter) | keep only the check and write in `Common`; read the counter in `Scrape_*` |
| An empty or unparsed price | `CInt` on an empty string | the regex `[^0-9]` and 0 for an empty one |

</details>

<details>
<summary>Excel: symptoms during development</summary>

| Symptom | Cause | Solution |
| --- | --- | --- |
| `FileNotFoundException` in Write Range | the file does not exist yet | Create New Workbook first |
| `Archive file cannot be size 0` (`FileFormatException`) | Create File makes an empty 0-byte file, and xlsx is a ZIP | use Create New Workbook |
| An extra sheet "Comfy" in a new file | the file was obtained by Copy File from another | Create New Workbook with the needed sheet name |
| Two sheets in a file | the sheet names in Create and Write do not match | the same name in both activities |
| "Option Strict On disallows implicit conversions from ILocalResource to Workbook" | the resource was put into the "Workbook" field | the path in the File field, leave "Workbook" empty |
| Delete Sheet offers a Google Sheets activity | an activity from the GSuite package was chosen | not needed; the package was removed from the project |
| A write error | the file is open in Excel or Numbers | close the file |
| The package `UiPath.Excel.Activities` is not found | Studio on Mac had no package feed | add a feed: Manage Packages → Settings → Sources |

</details>

<details>
<summary>Studio and expressions: symptoms during development</summary>

| Symptom | Cause | Solution |
| --- | --- | --- |
| "Integer cannot be converted to String" | a new variable has type String by default | change the type: Int32, DataTable (Browse for Types…) |
| `Min()` on an empty sequence gives an error | no item in stock | `.DefaultIfEmpty(0).Min()` |
| The expression `CInt("")` fails | an empty price | check for empty and use 0 |
| Unavailable MOYO items counted as available | the availability regex did not account for "закінчився" (41 unavailable items) | a simple rule: "Наличие" is empty and the price is above 0 |

</details>

<details>
<summary>Behaviour that is not an error but a design decision</summary>

| Observation | Explanation |
| --- | --- |
| COMFY failed, and Foxtrot and MOYO did not start | `Main` stops on a final error (fail-fast): process 2 requires three files from one run |
| MOYO: declared 148, collected 147 | one card without a price did not get into the file; the 5 % tolerance is meant for such cases |
| Prices coincided in all shops | a fact of the data; the winner is defined by availability and priority |
| Foxtrot won for 6 models | the assumption "all Foxtrot items are in stock" |
| Minimum 104, 179 codes in total | 104 codes exist in all three shops; another 29 in two and 46 in one shop |

</details>

## 15. Limitations and possible improvements

This section collects everything that is not fully implemented or rests on an assumption. Knowing the weak points of a solution is as important as knowing its strong ones: some of them are described above, some are gathered here in one list.

### 15.1. Limitations and assumptions

| № | Limitation | Consequence | Details |
| :---: | --- | --- | --- |
| 1 | **Foxtrot does not show availability in its listing**, all 109 of its items are treated as available | this is an assumption, not a confirmation of real stock; 6 winner rows of Foxtrot depend on it | [6.2](#62-how-product-availability-is-determined), [10.7](#107-assumptions-and-agreements) |
| 2 | **Completeness is checked with a 95 % tolerance and rounding down** (`Floor(siteCount × in_MinCoverage)`) | it protects against large breaks, but does not guarantee a complete catalogue: for MOYO the threshold is 140 of 148, and a result of 144 rows would have passed | [5.3](#53-scenarios) |
| 3 | **The configuration lives in the `Main.xaml` of process 1**: section URLs, file names and sheet names | one cannot claim that the shops are fully dynamic; adding a shop requires a new `Scrape_*.xaml` and a new call | [4.1](#41-the-mainxaml-orchestrator) |
| 4 | **The comparison is built for exactly three Excel files**; the sheet names (`Comfy`, `Foxtrot`, `Moyo`) are written in process 2 | adding a shop requires changes in both processes; changing `in_SheetName` in process 1 breaks reading | [7.4](#74-reading-the-files) |
| 5 | **The "one run" check relies on the write time of the files** (up to 30 minutes) | it is a heuristic: it rules out obviously old files but does not prove a common run | [7.3](#73-gate-1-the-files-exist-and-were-written-by-one-run) |
| 6 | **`expected.py` recomputes the input data and prints a summary**, but does not compare the output Excel line by line | it cannot be called a full automatic check of the output files; it implements the same rules and catches implementation errors but not errors of understanding the task | [13.3](#133-expectedpy-the-independent-check) |
| 7 | **The process has no e-mail sending**: the e-mail with the results was sent separately | item 2.6 of the assignment is done outside the solution | [1.2](#12-how-each-item-is-done-in-the-solution) |
| 8 | **Selectors are tied to titles and page markup** (`<html title='...'>`, classes, `data-testid`) | if a site changes its title or layout, they must be updated in the Object Repository | [4.2](#42-what-each-scrape_-does) |
| 9 | **A fixed pause** `Delay 00:00:05` in `Scrape_Comfy` | the pause does not depend on the page load speed | [4.2](#42-what-each-scrape_-does) |
| 10 | **9 items without an `SM-…` code** (8 Refurbished on MOYO and 1 Foxtrot card) are not matched | they land in "Остальные записи" with the status "Нет кода модели"; fuzzy matching by title is deliberately not implemented | [8.4](#84-what-the-project-does-not-do) |
| 11 | **In-stock prices of all common models are identical**, so the winner is defined by priority | this is a fact of the data; the assumption that these are manufacturer recommended prices is not proven | [11.2](#112-by-shop) |
| 12 | **The branches "Дороже минимальной цены" and "Нет в наличии ни в одном магазине"** do not fire on real data; the fourth variant of "Основание" ("Минимальная цена в M из N магазинов") did not occur in either the data or test A–D | the first two are verified by test A–D; the fourth text variant remains unverified | [9.4](#94-pass-3-the-decision-for-each-row), [13.4](#134-test-ad-four-edits) |
| 13 | **Performance**: passes 2 and 3 scan the whole table for each row (about 180 thousand comparisons per expression) | for 425 rows this is 6–7 seconds; on tens of thousands of rows grouping is needed | [9.7](#97-performance-and-limitations) |
| 14 | **The `in_MinCoverage` check is duplicated** in every `Scrape_*` and in `Common_ValidateAndSave` | a small remaining duplication | [4.2](#42-what-each-scrape_-does) |
| 15 | **Package versions differ in the two projects**: UIAutomation 26.10.9 and 26.10.10, WebAPI 2.5.2 and 2.6.0-preview | the projects build and work, but identical versions would be tidier | `project.json` of both projects |
| 16 | **Runs were checked only in Studio on macOS** (Preview, Apple silicon) | not checked on Windows or under Orchestrator; UiPath does not recommend the Preview Studio for production | [13.6](#136-what-was-not-checked), [14.1](#141-requirements) |

### 15.2. Possible improvements

| Improvement | Why |
| --- | --- |
| Move section URLs, thresholds and the priority order to Orchestrator Assets or `Config.xlsx` | change them without editing the scenario |
| Make the Excel sheet names parameters | now they are baked into process 2 |
| Read Foxtrot availability from the product page | remove the assumption "all Foxtrot items are in stock" and its effect on the 6 wins |
| Add an automatic line-by-line comparison of the output xlsx with a Python calculation | make verification of the output files fully automatic |
| Replace the fixed pause in `Scrape_Comfy` with waiting for an element | remove the dependence on load speed |
| A Dispatcher and a Performer with a queue (if items need to be processed one by one) | resilience and retries per item |
| A schedule (Trigger) and e-mail notifications on failure | work without a person |
| UiPath test cases instead of a manual protocol | repeatable checks |
| Grouping (`GroupBy`) instead of scanning the whole table in process 2 | performance on large volumes |
| Fallback selectors and a page-structure check before scraping starts | resilience to layout changes |
| Bring the package versions of the two projects to the same ones | tidiness |
| Automate package building with the command `uip solution pack` and move the Python check to CI | repeatable build and verification |

## 16. Questions and answers about the project

Questions that are natural to ask about the project, and the answers to them: 81 questions grouped by topic. The answers are in the first person. Click a group title to expand it.

<details>
<summary>Task and solution (7 questions)</summary>

**Q: Describe your solution in two or three sentences: what do the two processes do and how are they connected?**

**A:** I built two processes in one Solution. The first collects Samsung smartphones from COMFY, Foxtrot and MOYO across all pages, checks the number of rows against the counter on the site and writes three xlsx files. The second reads those files, finds the same models by the `SM-…` code, picks the lowest price among in-stock items and splits the result into "Минимальная стоимость" (104 models) and "Остальные записи" (321 rows). The processes are linked through Excel files, so the comparison can be re-run without scraping again.

**Q: Why two projects and not one?**

**A:** Scraping is slow (about 2–3 minutes) and depends on the sites; the comparison is fast (7 seconds) and depends only on files. Two projects let me re-run the comparison without crawling the sites again and debug the processes separately.

**Q: Why was the shared Common_ValidateAndSave extracted?**

**A:** The completeness check and the Excel write are the same for the three shops. One shared file instead of three copies (the DRY principle) means a rule is fixed in one place and all shops behave the same.

**Q: State the final numbers.**

**A:** COMFY 169, Foxtrot 109, MOYO 147, 425 in total. "Минимальная стоимость" 104 rows (COMFY 98, Foxtrot 6), "Остальные записи" 321. The sum 104 + 321 = 425.

**Q: What changed compared with the first version? Name the three main improvements.**

**A:** First: values moved into arguments instead of hard-coding. Second: a completeness check against the site counter with Throw and no writing of incomplete data, plus Retry Scope and Try Catch. Third: result verification (two self-checks, the independent expected.py, test A–D).

**Q: What weak points of your solution do you know?**

**A:** The Foxtrot assumption (no availability marker), the sheet names are baked into process 2, the 5 s Delay at COMFY, selectors are tied to the current layout, not checked on Windows and Orchestrator, scanning the whole table in process 2 will be slow on large volumes.

**Q: Why does COMFY win at equal prices?**

**A:** A single winner is needed, so a priority order is set: comfy.ua > foxtrot.com.ua > moyo.ua. All shops with the same minimum price are still listed in the column "Магазины с мин. ценой".

</details>

<details>
<summary>Studio basics (7 questions)</summary>

**Q: How does an argument differ from a variable? What directions are there?**

**A:** A variable lives inside one file, an argument passes data between files. Directions: In (inward), Out (outward), InOut (both ways). Example: in_SectionUrl is passed to Scrape_*, and the table ExtractedData goes to Common_ValidateAndSave as InOut.

**Q: What is a DataTable? How do you get the row count and a cell value?**

**A:** A table with named columns and rows in the robot's memory, like an Excel sheet. Row count: dt.Rows.Count; a cell value in a loop: CurrentRow("Цена"), then .ToString().

**Q: Why AndAlso and OrElse instead of And and Or?**

**A:** They are "lazy" operators: the right part is evaluated only if needed. For example, a IsNot Nothing AndAlso a.Rows.Count > 0 will not fail if a is empty.

**Q: Break down the expression Rows.Count >= CInt(Math.Floor(siteCount * in_MinCoverage)).**

**A:** The number declared by the site is multiplied by the threshold (0.95) and rounded down. The collected rows must be at least that many. Example: COMFY 169 × 0.95 = 160.55, rounded down 160; collected 169, the check passes.

**Q: What are the folders .objects, .local and .screenshots for? What goes into the archive?**

**A:** .objects is the Object Repository with selectors, it must be kept. .local and .screenshots are generated by Studio, they are restored automatically and are not needed in the archive.

**Q: Why is the project cross-platform? What are the limitations?**

**A:** I worked in Studio on macOS (Preview), where only cross-platform projects can be created. Limitations: Chrome only, modern UI activities, Excel Workbook activities without an installed Excel.

**Q: Why were the Excel Workbook activities used and not the classic ones?**

**A:** They work with the file directly without an installed Excel, and suit cross-platform and servers. The classic ones via Excel Process Scope need Excel and Windows.

</details>

<details>
<summary>Process 1: the Main.xaml orchestrator (7 questions)</summary>

**Q: What does the Main of process 1 do?**

**A:** It does not collect data itself but drives: prepares parameters, creates the folder and runs the three scrapers in turn, each inside a Retry Scope; the whole process is wrapped in a Try Catch.

**Q: How is the output folder formed?**

**A:** If in_OutputFolder is empty, Documents/UiPath/output is taken through Environment.GetFolderPath and Path.Combine, otherwise the passed path. So there is no hard-coded path, and everything works on any computer. Create Folder creates the folder if it does not exist.

**Q: What does Retry Scope do and what does it react to?**

**A:** It repeats the nested action on error (2 retries, 5 seconds pause). It reacts only to an exception. That is why the completeness check throws with Throw and does not just write a warning.

**Q: What happens on a final scraping error?**

**A:** The exception reaches the Try Catch in Main, "Критическая ошибка процесса: …" is written to the log, then Throw New Exception("Ошибка сбора данных: …") throws the error further so that the run counts as failed.

**Q: If COMFY failed, will Foxtrot start?**

**A:** No, Main follows the fail-fast principle. This is deliberate: process 2 requires three files from one run. Files already written stay intact, because incomplete data is not written, and the problematic site can be run separately.

**Q: Why does Catch both write to the log and throw the error again?**

**A:** The log is for diagnostics, and Throw is so that the caller sees the error (the run is marked failed) rather than "quietly finished".

**Q: What is hard-coding and how did you avoid it?**

**A:** Hard-coding is a value baked into the code (a path, URL, file name). I moved them into arguments: in_SectionUrl, in_FileName, in_OutputFolder, in_MinCoverage. The scrapers and the shared workflow contain no baked-in values; the values themselves are set centrally in Main.xaml. External configuration (Assets, Config.xlsx) does not exist yet.

</details>

<details>
<summary>Process 1: data collection (8 questions)</summary>

**Q: Why does Use Browser have "Open = If not open, Close = Always"?**

**A:** Each site starts with a clean tab, and after the work the tab is closed. This is also important for Retry Scope: a retry starts from a clean state. Without it there were failures when moving between sites.

**Q: How does the robot know how many items there should be?**

**A:** Get Text reads the counter from the page itself ("169 товаров"), the regex \d+ pulls the number into siteCount. If no number is found the result is 0, and the process will stop.

**Q: How do Extract Table Data and pagination work?**

**A:** You show a sample row, the activity finds the other similar ones and repeats this on every page. The Next link points to the button to press. The result is a DataTable.

**Q: Tell about 144 rows instead of 148 on MOYO.**

**A:** The button selector had the text "Показати ще 24" baked in, which changes during loading. The robot stopped finding the button and stopped. I compared the result with the counter, replaced the selector with stable attributes (tag, class, data-testid), and the data became complete.

**Q: Why are there 258 "raw" rows on MOYO and 147 in the file?**

**A:** The wizard takes the colour circles on the cards for rows. 111 of them have no price. I filter rows by a non-empty price (a Warn log says how many were dropped) and get 147.

**Q: Why is Foxtrot's "Наличие" column empty?**

**A:** The listing has no availability marker. The column is created empty so that the format matches the others, and all items are treated as in stock. This assumption is named in the README.

**Q: The wizard shows 42 rows with 112 on the site. What is wrong?**

**A:** The "Next" button is not configured. The Next link must be specified in the wizard.

**Q: How was the MOYO button selector built and what is an anchor?**

**A:** The button is found by tag BUTTON, class and data-testid. The anchor stayed in the end, but it describes the structure (a SPAN with the class btn_text) without text, so it does not break when the number changes.

</details>

<details>
<summary>Process 1: check and write (7 questions)</summary>

**Q: What does Common_ValidateAndSave do step by step?**

**A:** It checks the threshold parameter, writes "declared / collected" to the log, adds the column "Ссылка на сайт", stops if the site counter equals 0, checks four completeness conditions and either writes the xlsx or throws an error without writing.

**Q: What are the four completeness conditions?**

**A:** The table exists, it has rows, the links are unique (no duplicates), and the rows are at least Floor(siteCount × in_MinCoverage).

**Q: Why Throw here and not a warning in the log?**

**A:** Retry Scope reacts only to an exception, and an error must not lead to writing an incomplete file. Earlier the check only wrote Warn, and an empty file with one header row remained.

**Q: Compute the threshold for MOYO.**

**A:** Declared 148, threshold 148 × 0.95 = 140.6, rounded down 140. Collected 147 ≥ 140, the check passes. The old result of 144 would have passed too, so the tolerance does not replace comparison with the declared number.

**Q: Why a 95 % threshold and not 100 %?**

**A:** 100 % is impossible: on MOYO one item without a price legitimately does not get into the file. The threshold is the parameter in_MinCoverage, it can be tightened in one place.

**Q: How is the Excel file created and what did not work?**

**A:** Create New Workbook (mode Replace) and then Write Range Workbook. What did not work: writing to a non-existent file (FileNotFound), Create File (an empty 0-byte file, and xlsx is a ZIP), Copy File (an extra sheet).

**Q: Where does "Ссылка на сайт" come from?**

**A:** From the argument in_SectionUrl: New Uri(in_SectionUrl).GetLeftPart(UriPartial.Authority) gives the home page, for example https://comfy.ua.

</details>

<details>
<summary>Process 2: input and merge (8 questions)</summary>

**Q: What checks run at the input of process 2?**

**A:** Gate 1: all three files exist and were written by one run (a write-time spread of at most 30 minutes). Gate 2: all files have the five needed columns and at least one row. On failure a clear error is thrown.

**Q: How is "one run" checked?**

**A:** Through File.GetLastWriteTime the earliest and the latest write times of the three files are taken, and the difference in minutes must not exceed in_MaxSpreadMinutes. This is how the assignment requirement "files from one process" is checked. It is a heuristic: it rules out obviously old files but does not prove a common run.

**Q: Why dtComfy.Copy() when creating dtAll?**

**A:** The copy does not change the source table dtComfy. Then the Foxtrot and MOYO rows are added to it through Merge.

**Q: What does Merge Data Table do and why MissingSchemaAction = Add?**

**A:** It appends the source rows to the end of the destination. Add adds columns the destination lacks; here the columns are the same, it is a protective setting.

**Q: Why in_PriorityList and storeCount?**

**A:** The list sets the shop priority order and their number (Split(","c).Length), so there is no baked-in three in the code. "The model exists in all shops" is always compared with storeCount.

**Q: What happens if a shop's domain changes?**

**A:** The priority comes out as −1 and the process stops with the message "Обнаружен магазин, не указанный в in_PriorityList". This is deliberate, so that an unknown shop is not accepted silently.

**Q: Why is totalIn needed?**

**A:** It is the number of input rows (425). At the end the sum of rows of the two result files must equal it: this is how the process checks that nothing is lost.

**Q: What else is baked into the code of process 2?**

**A:** The sheet names Comfy, Foxtrot, Moyo when reading. This is a known limitation.

</details>

<details>
<summary>Process 2: three passes (8 questions)</summary>

**Q: How do you determine that a model from COMFY and the same model from MOYO are one product? What do you do if a title has two codes (as at Foxtrot)?**

**A:** I match by the factory code SM-…, not by title, because shop titles differ. The code is taken with the regex SM-[A-Z0-9]{5,}, the last occurrence: in 24 Foxtrot titles the code appears twice (the short SM-S942B, then the full SM-S942BZKGEUC), and the full one is needed, since it includes colour and region.

**Q: How does the price from the text "57 199 ₴" become a number?**

**A:** The regex [^0-9] removes all non-digits (spaces, the ₴ sign and MOYO's non-breaking space), and 57199 remains. If there are no digits the result is 0, not a CInt("") error.

**Q: How is "in stock" determined?**

**A:** "Наличие" is empty and the price is above zero. In process 1 the text "Товар закончился / закінчився" is kept only as the unavailability marker, and empty means "available".

**Q: How do priority and a tie work?**

**A:** Priority is the shop's index in in_PriorityList (0, 1, 2). The winner is a row that is in stock, with the minimum price, and with no other shop with the same price and a smaller number. So there is exactly one winner.

**Q: Why DefaultIfEmpty(0) in the minimum price expression?**

**A:** Min() on an empty sequence throws an exception. If the model is not in stock anywhere, DefaultIfEmpty(0) gives 0, and then the status "Нет в наличии ни в одном магазине" fires.

**Q: Why three passes over the table?**

**A:** The minimum per model cannot be found until the price and availability of all its rows are prepared (pass 1), and the winner cannot be assigned without the minimum (pass 2 gives aggregates, pass 3 the decision).

**Q: What does "Основание" mean and what variants are there?**

**A:** A text explanation of the choice. Variants: "В наличии только в одном магазине", "Самая низкая цена среди магазинов в наличии", "Цена одинакова во всех магазинах…; выбран по порядку приоритета", "Минимальная цена в M из N магазинов…". On real data "the same in all (3)" occurred 91 times, "the same … (2)" 11 times, "in one shop only" 2 times; the last variant ("Минимальная цена в M из N магазинов") did not occur in either the data or test A–D.

**Q: What about performance?**

**A:** Each expression scans the whole table: for 425 rows it is 7 seconds. On tens of thousands of rows GroupBy or a dictionary by code is needed.

</details>

<details>
<summary>Process 2: statuses and writing (7 questions)</summary>

**Q: How is a row's status determined and why does the order of checks matter?**

**A:** By nested Ifs in order: no code, the model is not in all shops, not in stock anywhere, this row is not in stock, the price is above the minimum, leader or not. The first condition that fires decides. For example, a row without a code gets its own status and does not go through the price check.

**Q: How are the result tables split and why exactly Keep and Remove?**

**A:** Two Filter Data Table activities by one condition Статус = МИНИМУМ: one keeps, the other removes. They complement each other without overlaps or gaps.

**Q: What self-checks are there before writing?**

**A:** First: the minimum must not contain an item with a non-empty "Наличие". Second: the sum of rows of the two tables must equal the number of input rows (425). Both throw an exception before the files are created.

**Q: What columns are in the result files and what is "Цена, грн"?**

**A:** "Минимальная стоимость": Код, Название, Цена, Цена грн, Магазин, Магазины с мин. ценой, Основание, Ссылка Url, Ссылка на сайт. "Остальные записи": Статус, Магазин, Код, Название, Цена, Цена грн, Наличие, Ссылка Url, Ссылка на сайт. "Цена, грн" is a number (57199) for checking and sorting, "Цена" is the original text.

**Q: What assumptions did you make?**

**A:** All Foxtrot items are considered in stock; an item without a price is considered unavailable; a model is defined by the SM-… code; at an equal price the shop higher in priority wins; availability is determined from the listing, not from the card.

**Q: Why did Foxtrot win for 6 models?**

**A:** For two it is the only one in stock, for four the price coincided with MOYO and Foxtrot has the higher priority (COMFY is not in stock). This depends on the assumption "all Foxtrot items are in stock".

**Q: What does the status "Нет кода модели SM-…" mean?**

**A:** The row cannot be matched by code (9 rows: 8 Refurbished on MOYO and 1 Foxtrot card). Such rows are not lost, they go to "Остальные" with their own status.

</details>

<details>
<summary>Testing (7 questions)</summary>

**Q: Why is test A–D needed if the process works on real data?**

**A:** On real data the prices of all shops coincided, so the branches "Дороже минимальной цены" and "Нет в наличии ни в одном магазине" never executed. A branch that never ran is confirmed by nothing, so I created the situations deliberately.

**Q: What do edits A, B, C and D check?**

**A:** A: the MOYO price is lower (a different winner, "Дороже минимальной"). B: the Foxtrot item is unavailable (exclusion from the minimum). C: the code is removed at COMFY (status "Нет кода"). D: the model is unavailable everywhere (status "Нет в наличии ни в одном магазине").

**Q: What are the expected and actual results of the test?**

**A:** Minimum 102, other 323, sum 425; it matched expected.py for all statuses. The minimum decreased by 2 because models C and D stopped winning.

**Q: What does expected.py do and what is its limitation?**

**A:** It independently repeats the rules in Python and compares the result with UiPath. Limitations: the rules are the same, so it catches implementation errors but not errors of understanding the task; moreover it prints a summary and does not compare the output Excel line by line.

**Q: What three layers of checks does the solution have?**

**A:** Self-checks inside the process, the independent re-computation expected.py, the control test A–D on copies of files.

**Q: What did you not check?**

**A:** A run on Windows and in other Studio versions, operation in Orchestrator, UiPath test cases, resilience to layout changes, availability inside the card.

**Q: How can you prove that 104 is right?**

**A:** The process log, expected.py and the independent re-computation from the xlsx agreed (425 / 104 / 321, COMFY 98 and Foxtrot 6). In addition, all 104 codes out of 179 unique ones exist in all three shops.

</details>

<details>
<summary>RPA and UiPath beyond the project (8 questions)</summary>

**Q: What does the UiPath platform consist of?**

**A:** Studio (development), Robot (execution), Orchestrator (running, queues, assets, logs), Assistant (running on the user's machine).

**Q: How do attended and unattended robots differ?**

**A:** Attended is started by a person in their session, unattended works on a server on a schedule or an event without a person.

**Q: Name the REFramework states.**

**A:** Init, Get Transaction Data, Process Transaction, End Process. Settings are read from Config.xlsx, items are taken from a queue.

**Q: Business Exception and System Exception: what is the difference?**

**A:** Business: the data breaks a rule, a retry will not help, the transaction is Failed. System: a technical failure, the transaction is retried with an application restart.

**Q: What are queues, assets and triggers for?**

**A:** A queue stores items with states for parallel processing and retries; assets store settings and credentials; triggers start a process on a schedule or an event.

**Q: Where to store passwords?**

**A:** In Orchestrator as a Credential asset or in a protected store, never in code, Excel or the log.

**Q: How to make a selector reliable?**

**A:** Rely on stable attributes (id, data-testid, class), do not use dynamic values and texts with numbers, use an anchor or fuzzy mode if needed.

**Q: What would you improve in the solution?**

**A:** Move URLs and thresholds to Config.xlsx or Assets, make the sheets parameters, check availability inside the Foxtrot card, add a schedule and notifications, UiPath test cases, grouping instead of scanning.

</details>

<details>
<summary>Error reference (7 questions)</summary>

**Q: How do you diagnose an error?**

**A:** I read the message in full, look at the Call Stack (which activity and file), the values in Locals, reproduce on a minimal piece and fix the cause, not the symptom.

**Q: What to do on a TimeoutException in Extract Table Data?**

**A:** Check that the page has loaded and the tab is the right one. In the project each site has its own block with "open if not open / close always"; add a Delay if needed.

**Q: Why could an empty xlsx with one header row appear?**

**A:** Earlier the completeness check only wrote a warning and did not stop the write. Now Throw stands before the write.

**Q: What does the error "ILocalResource to Workbook" mean and how to fix it?**

**A:** The path resource was put into the "Workbook" field. The path goes into the File field, "Workbook" is left empty.

**Q: Tell about the availability error on MOYO.**

**A:** The regex over the words "закончил/закінчил" did not catch "закінчився", and 41 unavailable items counted as available. I went back to the simple rule: "Наличие" is empty and the price is above zero.

**Q: What was wrong with Extract as Workflow?**

**A:** Extra activities (reading the COMFY counter) got into the shared file Common_ValidateAndSave, and while scraping Foxtrot the process failed on Get Text "169 товаров". The shared file must contain only the check and the write.

**Q: What was the hardest problem and what did it teach?**

**A:** 144 instead of 148 on MOYO: text with a number in the button selector. The conclusion: look for buttons by stable attributes and check the result against the reference on the site.

</details>

## 17. Screenshots

Nine illustrations: the designer and run logs in UiPath Studio, the Python check, the argument-passing window. Each lies in [`docs/img`](docs/img) and expands when you click its title.

<details>
<summary>1. The process 1 designer: <code>SamsungScraping/Main.xaml</code></summary>

![SamsungScraping: Main.xaml in the UiPath Studio designer](docs/img/01_designer_scraping.png)

The structure described in [section 4.1](#41-the-mainxaml-orchestrator) is visible: Try Catch and Process Tracking Scope, two assignments (`minCoverage`, `outputFolder`), Create Folder and the first Retry Scope with the call of `Scrape_Comfy.xaml`. Below are the project arguments; the status bar says "VB, Cross-platform version" (in Russian in the interface).

</details>

<details>
<summary>2. A process 1 run: the site counters</summary>

![A SamsungScraping run: declared on the site and collected](docs/img/02_output_scraping.png)

The Output panel during scraping. For COMFY and Foxtrot the lines `заявлено на сайте: 169 | собрано: 169` and `109 | 109`. The orange MOYO warning: `сырых строк 258, без цены: 111` and a list of dropped titles (colour circles on the cards) with links. On the left the Explorer shows the project, its dependencies and the six process files.

</details>

<details>
<summary>3. The end of the scraping log</summary>

![End of the scraping log: MOYO declared 148, collected 147](docs/img/03_output_scraping.png)

The tail of the same log: the continuation of the MOYO rows without a price, the final line `moyo.xlsx | заявлено на сайте: 148 | собрано: 147` and the process run time `00:02:21`. The Catch line with "Критическая ошибка процесса" on the canvas is part of the error handling ([section 4.1](#41-the-mainxaml-orchestrator)).

</details>

<details>
<summary>4. The process 2 designer: <code>SamsungComparison/Main.xaml</code></summary>

![SamsungComparison: Main.xaml in the UiPath Studio designer](docs/img/04_designer_comparison.png)

The lower part of process 2: the Else branch with `Throw` ("files not found…"), the Catch block with writing "Ошибка сравнения: …" and a repeated Throw, an empty Finally. Below is the variables panel (`outputFolder`, `dtComfy`, `dtFoxtrot` and others; [section 6.4](#64-variables-of-process-2)).

</details>

<details>
<summary>5. A process 2 run: the control line</summary>

![SamsungComparison: 425 input rows = 104 minimum + 321 other](docs/img/05_output_comparison.png)

The log: `Всего входных: 425 | Минимум: 104 | Остальные: 321 | Сумма: 425`. On the left the Explorer shows the dependencies of the SamsungComparison project (the Excel, System, Testing, UIAutomation and WebAPI packages). The files `AGENTS.md` and `CLAUDE.md` visible in the Explorer are created by UiPath tooling and are not part of the repository.

</details>

<details>
<summary>6. The Python check: real data</summary>

![expected.py: the summary on real data](docs/img/06_python_test_A-D.png)

Running `expected.py` in PyCharm: the files comfy, foxtrot, moyo (169, 109, 147 rows), the "РЕАЛЬНЫЕ ДАННЫЕ" (real data) summary (`425 | 104 | 321 | 425`) and the distribution of statuses, then the block "Пригодность кодов для теста" (suitability of codes for the test) with prices and availability of the four codes A–D. The screenshot shows the script version with a hard-coded folder; in the repository the folder can be passed as an argument ([section 13.3](#133-expectedpy-the-independent-check)).

</details>

<details>
<summary>7. The Python check: the calculation for test A–D</summary>

![expected.py: the summary after edits A–D](docs/img/07_python_test_A-D.png)

The continuation of the output: the block "ПОСЛЕ ПРАВОК ТЕСТА A–D" (after the test A–D edits) with the expected result `425 | 102 | 323 | 425` and the statuses (186, 102, 60, 46, 16, 10, 3, 2). The process finished with exit code 0.

</details>

<details>
<summary>8. The UiPath log on the A–D test data</summary>

![The process 2 log on test data: minimum 102, other 323](docs/img/08_uipath_test_A-D_log.png)

The actual UiPath result on the edited copies of the files: `Всего входных: 425 | Минимум: 102 | Остальные: 323 | Сумма: 425`. It matches the `expected.py` calculation on the previous screenshot. The canvas shows the Else branch with `Throw` and the Catch block.

</details>

<details>
<summary>9. Passing arguments to <code>Common_ValidateAndSave</code></summary>

![Invoke Workflow File window: Arguments for Common_ValidateAndSave](docs/img/09_invoke_workflow_arguments.png)

The "Dictionary" window of the Invoke Workflow File activity that calls the shared workflow from `Scrape_Comfy.xaml`: eight arguments with types and directions (`in_MinCoverage`: Double, In; `in_SheetName`, `in_OutputFolder`, `in_FileName`, `in_SectionUrl`: String, In; `siteCountText`: String, In; `siteCount`: Int32, In; `ExtractedData`: DataTable, InOut). More in [sections 2.5](#25-variables-and-arguments) and [5.1](#51-inputs).

</details>

## 18. Project structure

The tree shows the Solution folder that contains the file `SamsungPriceAutomation.uipx`. In the `tasks` monorepo it lives at `rpa/SamsungPriceAutomation/`.

```text
SamsungPriceAutomation/
├── SamsungPriceAutomation.uipx      UiPath Solution manifest (open this file in Studio)
├── resources/                       Solution resource definitions generated by Studio
├── SamsungScraping/                 process 1
│   ├── Main.xaml                    orchestrator: three shops in a row, Retry Scope and Try Catch
│   ├── Scrape_Comfy.xaml            one scenario per shop
│   ├── Scrape_Foxtrot.xaml
│   ├── Scrape_Moyo.xaml
│   ├── Common_ValidateAndSave.xaml  shared completeness check and Excel writer
│   ├── .objects/                    Object Repository: selectors for the Scrape_* scenarios
│   ├── .settings/, .project/, .tmh/ project settings and Studio service files
│   ├── entry-points.json            entry points and arguments
│   ├── Main.xaml.json               description of the Main.xaml arguments
│   ├── project.json                 project passport: dependencies, expression language, type
│   └── project.uiproj
├── SamsungComparison/               process 2
│   ├── Main.xaml                    input check, matching, three passes, self-checks, writing
│   ├── .objects/, .settings/, .project/, .tmh/
│   ├── entry-points.json
│   ├── Main.xaml.json
│   ├── project.json
│   └── project.uiproj
├── results/
│   ├── 2026-11-26/                  real run: comfy, foxtrot, moyo and the two result files
│   ├── test-A-D/                    control test: edited inputs and the result
│   └── README.md
├── verification/
│   ├── expected.py                  independent re-computation in Python
│   └── requirements.txt
├── docs/
│   ├── test_protocol.txt            protocol of the control test A–D
│   ├── run_log.txt                  UiPath run logs (shortened, see the file header)
│   └── img/                         nine illustrations
├── .gitignore
├── .gitattributes
├── README.md                        this file (English version)
├── README_RUS.md                    Russian version
└── README_UKR.md                    Ukrainian version
```

### Purpose of the important files

| File or folder | Purpose |
| --- | --- |
| `SamsungPriceAutomation.uipx` | the entry point for opening the solution in UiPath Studio; lists both projects |
| `SamsungScraping/Main.xaml` | the main file of process 1 (specified in `project.json` as the entry point); do not rename |
| `SamsungScraping/Scrape_*.xaml` | the scrapers of the three shops: open the section, read the counter, extract the table |
| `SamsungScraping/Common_ValidateAndSave.xaml` | completeness check and Excel write, shared by the three scrapers |
| `SamsungComparison/Main.xaml` | the whole of process 2: input check, three passes, self-checks, writing |
| `project.json` | project name and description, main file, packages (`dependencies`), expression language VisualBasic, type Portable |
| `entry-points.json`, `Main.xaml.json` | description of the entry point and its arguments (names, types, default values) |
| `.objects/` | Object Repository: selectors of counters, containers and buttons; `Scrape_*.xaml` refer to them by identifiers. Without this folder the scrapers will not find the page elements |
| `.settings/` | project settings (timeouts, delays of UI Automation activities) |
| `.project/` | `design.json` and the package-bindings cache `PackageBindingsMetadata.json` (generated by Studio) |
| `.tmh/config.json` | a Studio service file (test manager) |
| `resources/` | Solution resource definitions (package, process) |
| `results/` | Excel files of the real run and the control test (a data snapshot for a date) |
| `verification/expected.py`, `requirements.txt` | the independent re-computation and its dependency (`openpyxl==3.1.5`) |
| `docs/test_protocol.txt`, `docs/run_log.txt`, `docs/img/` | the test protocol, run logs, screenshots |
| `.gitignore` | keeps out of Git the local Studio cache (`.local/`, `.screenshots/`, `.storage/`), the Python environment, IDE and macOS service files, and the AI-agent instruction files generated by UiPath tooling |
| `.gitattributes` | uniform line endings (LF), binary files (`xlsx`, `png`) are left unchanged, files that Studio generates itself are marked as generated |

Not stored in the repository: `.local/` (package cache), `.screenshots/` and `.storage/` (temporary run data), `venv/`, `.idea/`, `.DS_Store`, `AGENTS.md` and `CLAUDE.md`.

## Data and disclaimer

The titles, prices and links in the result files are a snapshot of publicly visible shop listings, collected for demonstration. This project is not affiliated with COMFY, Foxtrot, MOYO or Samsung; all trademarks belong to their owners. Before running the scraper repeatedly, check each shop's terms of use and `robots.txt`.

## License

No licence is specified: the default copyright applies and all rights are reserved. The code is published for review.

## Author

[@Shrekulka](https://github.com/Shrekulka)
