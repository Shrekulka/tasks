"""Независимая проверка процесса 2 (SamsungComparison).

Скрипт заново считает «Минимальную стоимость» и «Остальные записи» по тем же трём
файлам (comfy.xlsx, foxtrot.xlsx, moyo.xlsx) и печатает итоги. Числа нужно сравнить
с тем, что записал UiPath-процесс (104 / 321 / сумма 425 на данных от 26.11.2026).

Запуск из папки проекта (рядом с файлом SamsungPriceAutomation.uipx):
    python verification/expected.py                       # папка results/2026-11-26
    python verification/expected.py путь/к/папке_с_xlsx   # любая другая папка
"""
import re, os, sys, copy
from collections import Counter
from openpyxl import load_workbook

# Папка с comfy.xlsx, foxtrot.xlsx, moyo.xlsx: первый аргумент командной строки
# или results/2026-11-26 рядом с папкой verification (работает после git clone)
HERE = os.path.dirname(os.path.abspath(__file__))
folder = os.path.abspath(
    sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, os.pardir, "results", "2026-11-26")
)

SHOPS = [("comfy.ua","comfy.xlsx"),("foxtrot.com.ua","foxtrot.xlsx"),("moyo.ua","moyo.xlsx")]
PRIORITY = {s:i for i,(s,_) in enumerate(SHOPS)}
TESTS = {"A":"SM-A077FLVGSEK","B":"SM-A077FZGGSEK","C":"SM-A077FZKGSEK","D":"SM-A085FDBGSEK"}

def code_of(name):
    m = re.findall(r"SM-[A-Z0-9]{5,}", name)
    return m[-1] if m else ""

rows = []
for shop, fn in SHOPS:
    ws = load_workbook(os.path.join(folder, fn)).worksheets[0]
    it = ws.iter_rows(values_only=True)
    head = next(it)
    ix = {h:i for i,h in enumerate(head)}
    n = 0
    for r in it:
        if r[ix["Название"]] is None: continue
        n += 1
        price = re.sub(r"\D","",str(r[ix["Цена"]] or ""))
        rows.append(dict(shop=shop, code=code_of(str(r[ix["Название"]])),
                         p=int(price) if price else 0,
                         av=not str(r[ix["Наличие"]] or "").strip()))
    print(f"{fn}: {n} строк")

def classify(rows):
    by = {}
    for r in rows:
        if r["code"]: by.setdefault(r["code"], set()).add(r["shop"])
    out = []
    for r in rows:
        if not r["code"]: out.append("Нет кода"); continue
        n = len(by[r["code"]])
        if n < len(SHOPS): out.append(f"Модель есть только в {n} из {len(SHOPS)}"); continue
        g = [x for x in rows if x["code"]==r["code"] and x["av"] and x["p"]>0]
        if not g: out.append("Нет в наличии ни в одном"); continue
        m = min(x["p"] for x in g)
        if not (r["av"] and r["p"]>0): out.append("Нет в наличии"); continue
        if r["p"] > m: out.append("Дороже минимальной цены"); continue
        lead = min((x for x in g if x["p"]==m), key=lambda x: PRIORITY[x["shop"]])
        out.append("МИНИМУМ" if lead["shop"]==r["shop"] else "Цена равна минимальной, выбран другой")
    return out

def summary(title, rows):
    c = Counter(classify(rows))
    mn = c.get("МИНИМУМ",0)
    print(f"\n== {title}")
    print(f"Всего входных: {len(rows)} | Минимум: {mn} | Остальные: {len(rows)-mn} | Сумма: {len(rows)}")
    for k,v in sorted(c.items(), key=lambda kv:-kv[1]):
        print(f"  {v:4d}  {k}")

summary("РЕАЛЬНЫЕ ДАННЫЕ", rows)
print("\n== Пригодность кодов для теста")
for t,c in TESTS.items():
    print(t, c, [(r["shop"], r["p"], "в наличии" if r["av"] else "НЕТ") for r in rows if r["code"]==c])

t = copy.deepcopy(rows)
for r in t:
    if r["shop"]=="moyo.ua" and r["code"]==TESTS["A"]: r["p"]=8299
    if r["shop"]=="foxtrot.com.ua" and r["code"]==TESTS["B"]: r["av"]=False
    if r["shop"]=="comfy.ua" and r["code"]==TESTS["C"]: r["code"]=""
    if r["code"]==TESTS["D"]: r["av"]=False

summary("ПОСЛЕ ПРАВОК ТЕСТА A–D", t)