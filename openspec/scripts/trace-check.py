#!/usr/bin/env python3
"""trace-check: проверка сквозной трассировки change OpenSpec (схема sdd-plus).

Использование:
  python openspec/scripts/trace-check.py openspec/changes/<name> [--strict] [--require-verified] [--json] [--master openspec/specs]
  python openspec/scripts/trace-check.py --master openspec/specs [--strict] [--json]
    (проверка master: глоссарий openspec/specs/glossary.md, мастер-матрица и блоки DEC/DM/CON/EX/DIA в каталогах capability)
  python openspec/scripts/trace-check.py --base-hash <capability> "<имя требования>" [--specs-dir openspec/specs]
  python openspec/scripts/trace-check.py --base-hash <capability> <ID блока> [--specs-dir openspec/specs]
    (печатает хеш требования в основной спеке: его записывают в **База:** у MODIFIED и REMOVED; для ID блока DEC/DM/CON/DIA -
     хеш блока в master-файле capability: его записывают в **База:** у блока со статусом changed)

В новом формате (колонка «Задачи проверки» в матрице) проверяется и бизнес-анализ intent/analysis.md: восемь разделов,
истории US-<feature>-NNN и колонка «Пользовательские истории» матрицы. В старом формате файл необязателен.
Блоки DEC/DM/CON/DIA нового формата сверяются с master (отсутствующий каталог master - сверка пропускается).

Код выхода: 0 - ошибок нет; 1 - есть ошибки (или предупреждения при --strict); 2 - неверные аргументы.
Только стандартная библиотека Python 3.8+.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REQ = r"REQ-[a-z0-9][a-z0-9-]*-\d{3}(?![A-Za-z0-9])"
SC = REQ + r"\.S\d+"
US = r"US-[a-z0-9][a-z0-9-]*-\d{3}(?![A-Za-z0-9])"  # пользовательская история: US-<feature>-NNN, определяется в intent/analysis.md
# ID блока: старый вид (DEC-001) и новый с номером фичи (DEC-feat-1234-001, CON-EVT-feat-1234-001)
OTHER = r"(?:CON|DM|DIA|DEC|EX)-(?:[A-Z]+-)?(?:[a-z0-9][a-z0-9-]*-)?\d{3}(?![A-Za-z0-9])"
# ID блока только нового вида (с номером фичи): признак нового формата, когда матрица не распознана
FEATURED_OTHER = r"(?:CON|DM|DIA|DEC|EX)-(?:[A-Z]+-)?[a-z0-9][a-z0-9-]*-\d{3}(?![A-Za-z0-9])"
DEF_DOCS = ("design.md", "data-model.md", "contracts.md", "diagrams.md")  # артефакты с блоками DEC/DM/CON/EX/DIA
ALL_DOCS = ["proposal.md", "design.md", "data-model.md", "contracts.md", "diagrams.md", "tasks.md", "traceability.md"]
STATUSES = {"planned", "implemented", "verified"}
BLOCK_STATUSES = ("new", "changed", "removed")  # поле «Статус» блока DEC/DIA/DM/CON; у EX его нет
STATUS_KINDS = ("DEC", "DIA", "DM", "CON")
ID_RE = re.compile(r"^>\s*\*\*Эпик:\*\*\s*(.+?)\s*·\s*\*\*Фича:\*\*\s*(.+?)\s*·\s*\*\*Задача аналитика:\*\*\s*(.+?)\s*$", re.M)
PLACEHOLDER = re.compile(r"\b(?:REQ|CON|DM|DIA|DEC|EX|US)-[A-Za-z-]*<|\bNNN\b|метрика:\s*<")
# Колонки матрицы нового формата: (роль, распознавание заголовка в нижнем регистре с «е» вместо «ё»). Порядок важен:
# более частные роли («Задачи проверки») стоят перед общими («Задачи»). «Пользовательские истории» проверяется после «Статус»:
# условие точное («us», «us ...», «us-...»), чтобы английское «status» не распозналось как колонка историй.
COLUMN_ROLES = (
    ("verify_tasks", lambda c: "задач" in c and ("провер" in c or "тест" in c)),
    ("tasks", lambda c: "задач" in c),
    ("status", lambda c: c.startswith("статус")),
    ("us", lambda c: c.startswith("пользовательск") or c == "us" or c.startswith(("us ", "us-"))),
    ("reason", lambda c: c.startswith("причин")),
    ("req", lambda c: "req" in c or c.startswith("требован")),
    ("dec", lambda c: "dec" in c or c.startswith("решен")),
    ("con", lambda c: "con" in c or c.startswith(("контракт", "пример"))),
    ("dm", lambda c: "dm" in c or c.startswith(("модел", "сущност"))),
    ("dia", lambda c: "dia" in c or c.startswith("диаграмм")),
    ("check", lambda c: c.startswith(("проверк", "верификац"))),
    ("replace", lambda c: c.startswith("замена") or "миграц" in c),
)
VERIFY_TASKS_ROLE = "verify_tasks"  # колонка, по которой матрица распознаётся как новый формат
TASK_ROLES = ("tasks", "verify_tasks")
NON_ID_ROLES = ("req", "status", "tasks", "verify_tasks", "check")  # колонки, в которых вид ID не проверяется
ROLE_TITLE = {"req": "Требование", "dec": "Решения", "con": "Контракты и примеры", "dm": "Модель данных", "dia": "Диаграммы",
              "tasks": "Задачи реализации", "verify_tasks": "Задачи проверки", "check": "Проверка", "status": "Статус",
              "us": "Пользовательские истории", "reason": "Причина", "replace": "Замена или миграция"}
US_ROLE = "us"  # колонка историй: обязательна в основной таблице нового формата
EMPTY_CELLS = ("", "-", "—")  # пустая ячейка матрицы или ячейка «не заполнено»
# Бизнес-анализ intent/analysis.md (новый формат): восемь обязательных разделов, (ключ, заголовок без номера)
ANALYSIS_FILE = "intent/analysis.md"
ANALYSIS_SECTIONS = (
    ("goal", "Проблема и цель"), ("roles", "Роли и заинтересованные стороны"), ("process", "Процесс"),
    ("stories", "Пользовательские истории"), ("rules", "Бизнес-правила"), ("scope", "Границы"),
    ("limits", "Ограничения, допущения, зависимости и риски"), ("terms", "Термины запроса"))
ANALYSIS_PLACEHOLDER = re.compile(r"<[^<>\n]{1,60}>|\bNNN\b")  # незаполненный шаблон в бизнес-анализе
KIND_ROLE = {"DEC": "dec", "CON": "con", "EX": "con", "DM": "dm", "DIA": "dia"}  # вид ID -> колонка, в которой он указывается
TASK_LINE = re.compile(r"^\s*-\s*\[[ xX]\]\s+(\d+(?:\.\d+)*)\s+(.*)")  # задача в tasks.md: номер и описание
TASK_REF = re.compile(r"\b(\d+(?:\.\d+)+)\b(\s*\(([^)]*)\))?")  # номер задачи в ячейке матрицы и сценарии в скобках: 2.2 (S1, S2)
TASK_MENTION = re.compile(r"\bзадач[аи]\s+((?:\d+(?:\.\d+)+)(?:\s*,\s*\d+(?:\.\d+)+)*)", re.I)  # «задача N.M», «задачи N.M, N.M» в тексте
BRACKET_ID = re.compile(r"\[(?:REQ|DEC|DM|CON|EX|DIA)-")  # скобки с ID в задачах - остаток старого формата
LINK_FIELD = re.compile(r"^\s*(?:-\s*)?\*\*(Реализует|Покрывает|Иллюстрирует):\*\*", re.M)  # поле-ссылка в теле блока - остаток старого формата
BLOCK_STATUS = re.compile(r"^[ \t]*(?:-[ \t]*)?\*\*Статус:\*\*[ \t]*(.*?)[ \t]*$", re.M)
BLOCK_BASE = re.compile(r"^[ \t]*(?:-[ \t]*)?\*\*База:\*\*[ \t]*([0-9a-f]{8})\b", re.M)
MASTER_BLOCK_DOCS = ("decisions.md", "contracts.md", "data-model.md", "diagrams.md")  # файлы master с блоками DEC/DM/CON/EX/DIA
MASTER_ROLES = ("req", "dec", "con", "dm", "dia", "check")  # колонки мастер-матрицы (openspec/specs/<capability>/traceability.md)
MASTER_ROLE_TITLE = {r: ROLE_TITLE[r] for r in MASTER_ROLES}
BLOCK_FILE = {"DEC": ("decisions.md",), "CON": ("contracts.md",), "EX": ("contracts.md",),
              "DM": ("data-model.md",), "DIA": ("data-model.md", "diagrams.md")}  # где блок лежит в master (DIA-001 - ER в data-model или diagrams)
TEST_TASK = re.compile(r"\s*тест\b", re.I)  # тестовая задача начинается со слова «Тест»


def norm(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def allowed_block_files(did):
    """Файлы master, где допустим блок: DIA-001 (ER-диаграмма) - в data-model.md или diagrams.md,
    остальные DIA (номера с 002) - только в diagrams.md."""
    kind = did.split("-")[0]
    if kind == "DIA":
        return BLOCK_FILE[kind] if did.rsplit("-", 1)[-1] == "001" else ("diagrams.md",)
    return BLOCK_FILE[kind]


def read_ids(txt):
    """Три значения (эпик, фича, задача аналитика) из начала файла: (значения, старый_формат, отсутствующие поля).
    Формат: три отдельные строки `- **Эпик:** …`; старая запись в одну строку через « · » принимается с предупреждением."""
    head = "\n".join(txt.splitlines()[:12])
    m = ID_RE.search(head)
    if m:
        return tuple(v.strip() for v in m.groups()), True, []
    vals, missing = [], []
    for name in ("Эпик", "Фича", "Задача аналитика"):
        mm = re.search(r"^[ \t]*(?:[-*>][ \t]*)?\*\*" + re.escape(name) + r":\*\*[ \t]*(.*?)[ \t]*$", head, re.M)
        if mm:
            vals.append(mm.group(1).strip())
        else:
            missing.append(name)
    return tuple(vals), False, missing


def trace_tables(text):
    """Таблицы матрицы: [[(номер строки, ячейки), ...], ...]; первая строка таблицы - заголовок.
    Таблица - подряд идущие строки, начинающиеся с «|»; строки-разделители пропускаются. «\\|» внутри ячейки - не разделитель."""
    tables, cur = [], []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            if cur:
                tables.append(cur)
                cur = []
            continue
        cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if cells and all(re.fullmatch(r":?-+:?", c) for c in cells):
            continue
        cur.append((i, cells))
    if cur:
        tables.append(cur)
    return tables


def col_low(title):
    """Заголовок колонки к нижнему регистру с «е» вместо «ё»."""
    return title.lower().replace("ё", "е").strip()


def role_of(title):
    """Роль колонки матрицы нового формата по заголовку; None - колонка не распознана."""
    c = col_low(title)
    return next((r for r, ok in COLUMN_ROLES if ok(c)), None)


def header_roles(header):
    """Роли колонок заголовка таблицы (None - колонка не распознана)."""
    return [role_of(c) for c in header]


def matrix_format(trace):
    """Формат матрицы: new - есть колонка «Задачи проверки»; old - REQ/«Требование» + «Статус» (+ «Сценарии», «Задачи») без неё;
    unknown - основной таблицы нет."""
    new = old = False
    for t in trace_tables(trace):
        low = [col_low(c) for c in t[0][1]]
        if not low:
            continue
        if VERIFY_TASKS_ROLE in header_roles(t[0][1]):
            new = True
        elif (low[0] == "req" and any(c.startswith("статус") for c in low)) or (
                low[0].startswith("требован") and any(c.startswith("сценар") for c in low) and any("задач" in c for c in low)):
            old = True
    return "new" if new else "old" if old else "unknown"


def looks_new_format(texts, trace, tasks, tasks_t):
    """Признаки нового формата для change без распознанной матрицы (файла нет, он пуст или заголовок не распознан):
    блок с ID вида DEC-<feature>-NNN; при отсутствии признаков старого формата (короткие ID блоков DEC-001, поля-ссылки
    «Реализует / Покрывает / Иллюстрирует») - задачи в tasks.md без скобок с ID или таблица с заголовком «Требование»."""
    heads = [m.group(1) for d in DEF_DOCS if d in texts for m in re.finditer(r"^#{2,4}\s+(" + OTHER + ")", texts[d], re.M)]
    if any(re.fullmatch(FEATURED_OTHER, h) for h in heads):
        return True
    old_evidence = any(not re.fullmatch(FEATURED_OTHER, h) for h in heads) or any(
        LINK_FIELD.search(texts[d]) for d in DEF_DOCS if d in texts)
    if old_evidence:
        return False
    if tasks and not any(BRACKET_ID.search(line) for line in tasks_t.splitlines()):
        return True
    return any(t[0][1] and col_low(t[0][1][0]).startswith("требован") for t in trace_tables(trace))


def matrix_missing_message(trace, trace_exists):
    """Ошибка для change нового формата без распознанной матрицы; добавляет причину и нераспознанные колонки, если таблица есть."""
    if not trace_exists:
        reason = "файла нет"
    elif not trace.strip():
        reason = "файл пуст"
    else:
        reason = "нет основной таблицы или заголовок не распознан"
    msg = f"таблица требований не найдена или заголовок не распознан ({reason}); " \
          f"для нового формата нужны колонки «Требование», «Пользовательские истории», «Статус», «Задачи проверки»"
    for t in trace_tables(trace):
        line, header = t[0]
        roles = header_roles(header)
        if not header or "req" not in roles:
            continue
        bad = [c for c, r in zip(header, roles) if r is None]
        detail = f"нераспознанные колонки: {', '.join('«' + c + '»' for c in bad)}" if bad else ""
        if VERIFY_TASKS_ROLE not in roles:
            detail += "; " if detail else ""
            detail += "нет колонки «Задачи проверки»"
        return f"traceability.md:{line}: {msg}" + (f" ({detail})" if detail else "")
    return f"traceability.md: {msg}"


def map_columns(cells, where, errs):
    """Роли колонок таблицы нового формата: {роль: индекс}. Не распознанная или повторная роль - ошибка с названием колонки."""
    roles = {}
    for k, title in enumerate(cells):
        role = role_of(title)
        if role is None:
            errs.append(f"{where}: колонка «{title}» не распознана (допустимы: "
                        f"{', '.join(ROLE_TITLE[r] for r in ('req', 'us', 'dec', 'con', 'dm', 'dia', 'tasks', 'verify_tasks', 'check', 'status', 'reason', 'replace'))})")
        elif role in roles:
            errs.append(f"{where}: две колонки «{ROLE_TITLE[role]}»: «{cells[roles[role]]}» и «{title}»")
        else:
            roles[role] = k
    return roles


def digest(lines):
    """Хеш блока: пустые строки, строки **База:**, **Изменение:** и **Статус:** не учитываются, концевые пробелы тоже.
    Так хеш блока в master совпадает с хешем блока delta после его синхронизации."""
    keep = [l.rstrip() for l in lines if l.strip() and not re.match(r"^\s*-\s*\*\*(?:База|Изменение|Статус):\*\*", l)]
    return hashlib.sha256("\n".join(keep).encode("utf-8")).hexdigest()[:8]


def norm_term(s):
    """Ключ глоссария: нижний регистр, ё -> е, схлопнутые пробелы, без концевой пунктуации."""
    return re.sub(r"\s+", " ", s.lower().replace("ё", "е")).strip(" .;:")


def block_entries(text):
    """Блоки артефакта: [(ID, номер строки заголовка, хеш тела)] по заголовкам ### (2-4 решётки) с ID блока.
    Тело блока - до следующего заголовка того же или более высокого уровня."""
    res, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(#{2,4})\s+(" + OTHER + ")", line)
        if not m:
            continue
        level, did = len(m.group(1)), m.group(2)
        j = i + 1
        while j < len(lines):
            h = re.match(r"^(#{1,6})\s", lines[j])
            if h and len(h.group(1)) <= level:
                break
            j += 1
        res.append((did, i + 1, digest(lines[i + 1:j])))
    return res


def master_caps(master_root):
    """[(capability, каталог)] master (openspec/specs): каталоги с spec.md, traceability.md или файлами блоков.
    Файлы в корне master (glossary.md и пр.) capability не считаются."""
    res = {}
    for fn in ("spec.md", "traceability.md") + MASTER_BLOCK_DOCS:
        for f in master_root.rglob(fn):
            if f.is_file() and f.parent != master_root:
                res[f.parent.relative_to(master_root).as_posix()] = f.parent
    return sorted(res.items())


def master_block_hashes(master_root):
    """{ID: [(capability, файл, номер строки, хеш)]} блоков во всех capability-каталогах master (openspec/specs)."""
    res = {}
    if not master_root.is_dir():
        return res
    for cap, capdir in master_caps(master_root):
        for fn in MASTER_BLOCK_DOCS:
            f = capdir / fn
            if f.is_file():
                for did, line, h in block_entries(f.read_text(encoding="utf-8")):
                    res.setdefault(did, []).append((cap, fn, line, h))
    return res


def req_hashes(text):
    """[(секция, имя, хеш)] для каждого `### Requirement:`; блок кончается на следующем `##` или `###`."""
    res, section, name, buf = [], None, None, []
    for line in text.splitlines():
        if re.match(r"^##\s", line) or re.match(r"^###\s", line):
            if name is not None:
                res.append((section, name, digest(buf)))
            name, buf = None, []
            m = re.match(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements", line)
            if m:
                section = m.group(1)
            elif re.match(r"^##\s", line):
                section = None
            m = re.match(r"^###\s+Requirement:\s*(.+)", line)
            if m:
                name, buf = m.group(1).strip(), [line]
        elif name is not None:
            buf.append(line)
    if name is not None:
        res.append((section, name, digest(buf)))
    return res


def base_req(s):
    return re.sub(r"\.S\d+$", "", s)


def parse_spec(path, change, errs, warns, renames=None):
    blocks, section, cur = [], None, None
    rel = path.relative_to(change).as_posix()
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements", line)
        if m:
            section, cur = m.group(1), None
            continue
        if re.match(r"^##\s", line) and not m:
            section, cur = None, None
            continue
        m = re.match(r"^###\s+Requirement:\s*(.+)", line)
        if section == "RENAMED" and renames is not None:
            mf = re.match(r"^\s*-\s*FROM:\s*`?###\s+Requirement:\s*(.+?)`?\s*$", line)
            mt = re.match(r"^\s*-\s*TO:\s*`?###\s+Requirement:\s*(.+?)`?\s*$", line)
            if mf:
                renames.append({"from": mf.group(1), "to": None, "where": f"{rel}:{i}",
                                "cap": path.parent.relative_to(change / "specs").as_posix()})
            elif mt and renames and renames[-1]["to"] is None:
                renames[-1]["to"] = mt.group(1)
        if m and section in ("ADDED", "MODIFIED", "REMOVED"):
            cur = {"name": m.group(1).strip(), "id": None, "scenarios": [], "section": section,
                   "type": "", "base": None, "src": None, "where": f"{rel}:{i}",
                   "cap": path.parent.relative_to(change / "specs").as_posix()}
            blocks.append(cur)
            continue
        if cur is None:
            continue
        m = re.search(r"\*\*ID:\*\*\s*(" + REQ + ")", line)
        if m and cur["id"] is None:
            cur["id"] = m.group(1)
        m = re.search(r"\*\*База:\*\*\s*([0-9a-f]{8})\b", line)
        if m and cur["base"] is None:
            cur["base"] = m.group(1)
        m = re.search(r"\*\*Источник:\*\*\s*(\S.*)", line)
        if m and cur["src"] is None:
            cur["src"] = m.group(1).strip()
        m = re.search(r"\*\*Тип:\*\*\s*(\w+)", line)
        if m and not cur["scenarios"]:
            cur["type"] = m.group(1).upper()
        m = re.match(r"^####\s+Scenario:\s*(.*)", line)
        if m:
            s = re.match("(" + SC + ")", m.group(1).strip())
            if s:
                cur["scenarios"].append(s.group(1))
            else:
                errs.append(f"{rel}:{i}: сценарий без ID вида REQ-<capability>-<feature>-NNN.S<k>: «{m.group(1).strip()}»")
    return blocks


def read_tasks(tasks_t):
    """{номер: описание} задач вида «- [ ] N.M Описание» из tasks.md."""
    tasks = {}
    for line in tasks_t.splitlines():
        m = TASK_LINE.match(line)
        if m:
            tasks[m.group(1)] = m.group(2)
    return tasks


def task_key(n):
    """Ключ для сортировки номеров задач по числам: 2.10 после 2.9."""
    return tuple(int(x) for x in n.split("."))


def check_matrix_new(trace, tasks, req_ids, require_verified, errs, warns):
    """Новый формат: матрица - единственный источник связей, тела блоков с матрицей не сверяются.
    Обрабатываются только таблицы с колонкой «Требование» и «Статус» (основная) или «Причина» (удаляемые требования);
    таблица с «Требование» и колонками задач, но без «Статус», - ошибка; остальные таблицы (например, примечания) пропускаются.
    Возвращает собранные из таблиц связи (см. check_new_format_coverage)."""
    st = {"rows": 0, "in_cells": set(), "used_tasks": set(), "listed": set(),  # ID в «своих» колонках; задачи; REQ основной таблицы
          "main_rows": {}, "removed_rows": set(), "header_failed": False,  # любой REQ основной таблицы (номер строки); REQ таблицы удаляемых; заголовок основной не разобран
          "impl_tasks": set(), "verify_tasks": set(), "scen_checked": {}, "used_stories": set(),  # задачи по колонкам; сценарии в скобках у задач проверки; истории US, указанные в матрице
          "us_ready": False}  # основная таблица разобрана и колонка историй в ней есть
    for t in trace_tables(trace):
        hline, header = t[0]
        where_h = f"traceability.md:{hline}"
        head = header_roles(header)
        if "req" not in head:
            continue  # не таблица требований (например, примечания)
        if "status" in head and "reason" in head:
            errs.append(f"{where_h}: в таблице одновременно есть колонки «Статус» и «Причина»: раздели основную таблицу и удаляемые требования")
            continue
        if "status" not in head and "reason" not in head:
            if not any(r in TASK_ROLES + ("check",) for r in head):
                continue  # нет ни статуса, ни задач - не основная таблица
            errs.append(f"{where_h}: в таблице требований нет колонки «Статус»")
        is_removed, has_status = "reason" in head, "status" in head
        n_errs = len(errs)
        roles = map_columns(header, where_h, errs)
        if len(errs) > n_errs:
            if not is_removed:
                st["header_failed"] = True
            continue  # заголовок с ошибкой (неизвестная или повторная колонка): строки проверять нечем - иначе каскад ошибок
        if has_status and US_ROLE not in roles:
            errs.append(f"{where_h}: в основной таблице нет колонки «Пользовательские истории» "
                        f"(ID историй из intent/analysis.md через запятую или «-»)")
        elif has_status:
            st["us_ready"] = True
        for i, cells in t[1:]:
            where = f"traceability.md:{i}"
            if len(cells) > len(header):
                errs.append(f"{where}: в строке больше ячеек, чем в заголовке таблицы")
                cells = cells[:len(header)]
            cells += [""] * (len(header) - len(cells))
            if all(c in ("", "-") for c in cells):
                continue  # строка-заполнитель
            rid = cells[roles["req"]]
            if not re.fullmatch(REQ, rid):
                errs.append(f"{where}: в колонке «Требование» нет ID требования: «{rid}»")
                continue
            if is_removed:
                st["removed_rows"].add(rid)
                if rid in req_ids:
                    errs.append(f"{where}: {rid} не удаляется ({req_ids[rid]['section']}), но указан в таблице удаляемых требований")
                continue
            st["main_rows"][rid] = i
            if rid not in req_ids:
                continue  # неизвестный или REMOVED REQ: сообщения выдаются в check_new_format_coverage и в общей проверке ссылок
            st["listed"].add(rid)
            st["rows"] += 1
            if has_status:
                status = cells[roles["status"]].lower()
                if status not in STATUSES:
                    errs.append(f"{where}: {rid}: статус «{status}» не из {sorted(STATUSES)}")
                elif require_verified and status != "verified":
                    errs.append(f"{where}: {rid}: статус {status}, требуется verified")
            actual = {s.split(".")[-1] for s in req_ids[rid]["scenarios"]}
            found = impl_found = False
            for role in TASK_ROLES:
                if role not in roles:
                    continue
                for m in TASK_REF.finditer(cells[roles[role]]):
                    found = True
                    n, brackets = m.group(1), m.group(3)
                    st["used_tasks"].add(n)
                    if n not in tasks:
                        errs.append(f"{where}: {rid}: задача {n} не найдена в tasks.md")
                    else:
                        st["impl_tasks" if role == "tasks" else "verify_tasks"].add(n)
                    if role == "tasks":
                        impl_found = True
                        if brackets:
                            warns.append(f"{where}: {rid}: у задачи {n} в «Задачах реализации» указаны скобки «({brackets})»: "
                                         f"сценарии учитываются только у задач проверки")
                        continue
                    for s in re.findall(r"S\d+", brackets or ""):  # сценарии в скобках учитываются только у задач проверки
                        st["scen_checked"].setdefault(rid, set()).add(s)
                        if s not in actual:
                            errs.append(f"{where}: {rid}: сценария {s} нет в спецификации")
            if not found:
                errs.append(f"{where}: {rid}: не указана ни одна задача (нужны номера из tasks.md в «Задачи реализации» или «Задачи проверки»)")
            elif "tasks" in roles and not impl_found:
                warns.append(f"{where}: {rid}: в «Задачах реализации» нет ни одной задачи (каждое REQ покрывается задачей реализации)")
            if "check" in roles:
                # в «Проверке» свободный текст: вид ID в нём не проверяется, упомянутые задачи должны существовать
                for m in TASK_MENTION.finditer(cells[roles["check"]]):
                    for n in re.findall(r"\d+(?:\.\d+)+", m.group(1)):
                        if n not in tasks:
                            errs.append(f"{where}: {rid}: в «Проверке» указана задача {n}, которой нет в tasks.md")
            if US_ROLE in roles:
                cell = cells[roles[US_ROLE]]
                stories = re.findall(US, cell)
                st["used_stories"].update(stories)
                if cell.lower() in EMPTY_CELLS:
                    warns.append(f"{where}: {rid}: не указана ни одна пользовательская история "
                                 f"(допустимо для технического требования; причину запиши в «Примечаниях»)")
                elif not stories:
                    errs.append(f"{where}: {rid}: в колонке «Пользовательские истории» нет ID истории: «{cell}»")
            for role, k in roles.items():
                if role in NON_ID_ROLES:
                    continue
                for o in re.findall(OTHER, cells[k]):
                    kind = o.split("-")[0]
                    if KIND_ROLE[kind] != role:
                        errs.append(f"{where}: {rid}: {o} указан в колонке «{ROLE_TITLE[role]}», "
                                    f"а относится к колонке «{ROLE_TITLE[KIND_ROLE[kind]]}»")
                    else:
                        st["in_cells"].add(o)
                for other_req in re.findall(REQ, cells[k]):
                    errs.append(f"{where}: {rid}: ID требования {other_req} вне колонки «Требование»")
    return st


def analysis_sections(text):
    """{ключ: (номер строки заголовка, текст тела)} разделов intent/analysis.md; раздела нет - ключа нет.
    Заголовок уровня 2-4: номер (необязателен) + название из ANALYSIS_SECTIONS; тело - до заголовка того же или более высокого уровня."""
    lines = text.splitlines()
    heads = []
    for i, line in enumerate(lines, 1):
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            title = re.sub(r"^\d+[.)]\s*", "", m.group(2).strip())
            key = next((k for k, t in ANALYSIS_SECTIONS if title.lower().startswith(t.lower())), None)
            heads.append((i, len(m.group(1)), key))
    res = {}
    for n, (i, level, key) in enumerate(heads):
        if key is None or key in res:
            continue
        end = next((h[0] for h in heads[n + 1:] if h[1] <= level), len(lines) + 1)
        res[key] = (i, lines[i:end - 1])
    return res


def read_stories(sec_text, offset, errs):
    """Истории из раздела «Пользовательские истории»: {ID: [(номер строки, критерии приёмки), ...]}.
    История - строка таблицы с ID US-... в первой ячейке; критерии - ячейка колонки «Критерии приёмки» (последняя, если её нет)."""
    stories = {}
    for t in trace_tables(sec_text):
        k = next((k for k, c in enumerate(col_low(h) for h in t[0][1]) if c.startswith("критери")), len(t[0][1]) - 1)
        for line, cells in t[1:]:
            uid = cells[0] if cells else ""
            if re.fullmatch(US, uid):
                stories.setdefault(uid, []).append((offset + line, cells[k] if k < len(cells) else ""))
            elif uid.lower().startswith("us-"):
                errs.append(f"{ANALYSIS_FILE}:{offset + line}: строка истории с ID «{uid}» не вида US-<feature>-NNN")
    return stories


def check_analysis(text, ref, feat, errs):
    """Новый формат: проверки intent/analysis.md - файл, идентификаторы, восемь разделов, плейсхолдеры, истории
    (дубликат ID, номер фичи, критерии приёмки). Возвращает {ID истории: номер строки}."""
    if text is None:
        errs.append(f"{ANALYSIS_FILE}: файл отсутствует (создай бизнес-анализ сразу после intent/intent.md; "
                    f"для технического change заполни разделы строкой «Не применимо: причина»)")
        return {}
    avals, _, amissing = read_ids(text)
    if amissing:
        errs.append(f"{ANALYSIS_FILE}: в начале файла нет строк: {', '.join(amissing)} "
                    f"(нужны три отдельные строки: - **Эпик:** …, - **Фича:** …, - **Задача аналитика:** …)")
    elif ref and avals != ref:
        errs.append(f"{ANALYSIS_FILE}: идентификаторы ({' | '.join(avals)}) отличаются от артефактов")
    for i, line in enumerate(text.splitlines(), 1):
        clean = re.sub(r"`[^`]*`|<!--.*?-->", " ", line)
        if ANALYSIS_PLACEHOLDER.search(clean) or PLACEHOLDER.search(clean):
            errs.append(f"{ANALYSIS_FILE}:{i}: остался плейсхолдер шаблона: {line.strip()[:80]}")
    secs = analysis_sections(text)
    for n, (key, title) in enumerate(ANALYSIS_SECTIONS, 1):
        if key not in secs:
            errs.append(f"{ANALYSIS_FILE}: нет раздела «{n}. {title}» (заголовок обязателен всегда; "
                        f"для технического change внутри - «Не применимо: причина»)")
    stories = {}
    if "stories" in secs:
        hline, body = secs["stories"]
        for uid, rows in sorted(read_stories("\n".join(body), hline, errs).items()):
            stories[uid] = rows[0][0]
            line, criteria = rows[0]
            if len(rows) > 1:
                errs.append(f"{ANALYSIS_FILE}:{rows[1][0]}: дубликат ID истории {uid}")
            if feat and not re.fullmatch(r"US-" + re.escape(feat) + r"-\d{3}", uid):
                errs.append(f"{ANALYSIS_FILE}:{line}: ID истории {uid} без номера фичи change: в новом формате ID истории имеет вид US-{feat}-NNN")
            if criteria.lower() in EMPTY_CELLS or ANALYSIS_PLACEHOLDER.search(criteria):
                errs.append(f"{ANALYSIS_FILE}:{line}: у истории {uid} не заполнены «Критерии приёмки»")
    return stories


def check_story_coverage(stories, used, errs):
    """Новый формат: каждая история из intent/analysis.md указана хотя бы в одной строке матрицы."""
    for uid, line in sorted(stories.items()):
        if uid not in used:
            errs.append(f"{ANALYSIS_FILE}:{line}: история {uid} не указана ни в одной строке traceability.md")


def check_story_refs(texts, stories, errs):
    """Новый формат: US-... в артефактах и в intent/analysis.md - только существующие истории."""
    for name, t in texts:
        if t is None:
            continue
        for i, line in enumerate(t.splitlines(), 1):
            for u in sorted(set(re.findall(US, line))):
                if u not in stories:
                    where = " (нет в intent/analysis.md)" if name == "traceability.md" else ""
                    errs.append(f"{name}:{i}: ссылка на несуществующую историю {u}{where}")


def check_new_format_coverage(st, tasks, req_ids, removed, defs, feat, errs, warns):
    """Новый формат, сводка по матрице: полнота основной таблицы, сценарии и задачи проверки, удаляемые требования, сироты.
    Если заголовок основной таблицы не разобран, проверки по её строкам пропускаются: достаточно ошибки о заголовке."""
    if not st["header_failed"]:
        for rid, b in req_ids.items():
            if rid not in st["listed"]:
                errs.append(f"{b['where']}: {rid} нет в основной таблице traceability.md")
            if rid not in st["scen_checked"]:
                warns.append(f"{b['where']}: {rid} без задачи проверки в traceability.md")
            for s in b["scenarios"]:
                if s.split(".")[-1] not in st["scen_checked"].get(rid, set()):
                    warns.append(f"{b['where']}: сценарий {s} не назван в скобках ни одной задачи проверки в traceability.md")
        for rid in sorted(removed):
            if rid in st["main_rows"]:
                errs.append(f"traceability.md:{st['main_rows'][rid]}: {rid} (REMOVED) указан в основной таблице: для REMOVED нужна строка "
                            f"в таблице «Удаляемые требования», в основной таблице его быть не должно")
            elif rid not in st["removed_rows"]:
                errs.append(f"traceability.md: {rid} (REMOVED) не указан ни в основной таблице, ни в таблице удаляемых требований")
        for n in tasks:
            if n not in st["used_tasks"]:
                warns.append(f"tasks.md: задача {n} не указана в traceability.md («Задачи реализации» или «Задачи проверки»)")
        for n in sorted(st["verify_tasks"] | st["impl_tasks"], key=task_key):
            is_test = bool(TEST_TASK.match(tasks[n]))
            if n in st["verify_tasks"] and not is_test:
                warns.append(f"tasks.md: задача {n} указана в «Задачах проверки», но не начинается с «Тест:»")
            if n in st["impl_tasks"] and is_test:
                warns.append(f"tasks.md: тестовая задача {n} указана в «Задачах реализации», а не в «Задачах проверки»")
    ex_con = set()  # контракты, на которые ссылается хоть один EX через поле «Контракт:»
    for did, d in defs.items():
        if did.startswith("EX-"):
            for line in d["body"].splitlines():
                if "**Контракт:**" in line:
                    ex_con |= set(re.findall(OTHER, line))
    for did, d in defs.items():
        kind = did.split("-")[0]
        # удаляемый блок не обязан быть в матрице; changed/removed сохраняют ID блока master (номер прежней фичи)
        m = BLOCK_STATUS.search(d["body"])
        bst = m.group(1).strip().lower().split()[0].rstrip("(") if m else ""
        if did not in st["in_cells"] and not st["header_failed"] and bst != "removed":
            errs.append(f"{d['doc']}:{d['line']}: {did} не указан в traceability.md в колонке «{ROLE_TITLE[KIND_ROLE[kind]]}» (сирота)")
        if feat and bst not in ("changed", "removed") and not re.fullmatch(r"(?:[A-Z]+-)?" + re.escape(feat) + r"-\d{3}", did[len(kind) + 1:]):
            sample = f"CON-EVT-{feat}-NNN" if kind == "CON" else f"{kind}-{feat}-NNN"
            errs.append(f"{d['doc']}:{d['line']}: ID {did} без номера фичи change: в новом формате ID нового блока имеет вид {sample}")
        if kind == "CON" and did not in ex_con:
            warns.append(f"{d['doc']}:{d['line']}: {did} не иллюстрирует ни один пример (нет EX с полем «Контракт: {did}»)")


def check_new_format_leftovers(defs, errs, warns):
    """Новый формат: остатки старого в телах блоков (поля-ссылки) и поле «Статус» блоков DEC/DIA/DM/CON."""
    for did, d in defs.items():
        where = f"{d['doc']}:{d['line']}"
        fields = sorted(set(LINK_FIELD.findall(d["body"])))
        if fields:
            warns.append(f"{where}: в блоке {did} осталось поле-ссылка {', '.join('**' + f + ':**' for f in fields)}: "
                         f"связь с требованиями задаётся только в traceability.md")
        if did.split("-")[0] not in STATUS_KINDS:
            continue
        m = BLOCK_STATUS.search(d["body"])
        if not m:
            warns.append(f"{where}: у блока {did} нет поля «Статус» ({' | '.join(BLOCK_STATUSES)})")
        elif not re.fullmatch(r"(new|changed|removed)(?:\s*\(.*\))?", m.group(1).strip().lower()):
            line = d["line"] + d["body"][:m.start()].count("\n") + 1
            errs.append(f"{d['doc']}:{line}: {did}: статус «{m.group(1).strip()}» не из {' | '.join(BLOCK_STATUSES)}")


def check_glossary_change(design_text, errs, warns):
    """Новый формат: глоссарий design.md - таблица «Термин | Значение | Статус» (new | changed | removed),
    термин и значение заполнены, дублей термина нет. Таблица без «Термин» - не глоссарий."""
    if design_text is None:
        return
    seen = {}
    for t in trace_tables(design_text):
        hline, header = t[0]
        low = [col_low(c) for c in header]
        if not low or not low[0].startswith("термин"):
            continue
        k_st = next((k for k, c in enumerate(low) if c.startswith("статус")), None)
        k_val = next((k for k, c in enumerate(low) if c.startswith(("значен", "определен"))), 1)
        if k_st is None:
            errs.append(f"design.md:{hline}: в таблице глоссария нет колонки «Статус» ({' | '.join(BLOCK_STATUSES)})")
        for i, cells in t[1:]:
            if not any(c.strip() for c in cells):
                continue  # пустая строка шаблона
            cells = cells + [""] * (len(header) - len(cells))
            term = cells[0].strip()
            if not term:
                errs.append(f"design.md:{i}: в таблице глоссария пустой термин")
                continue
            key = norm_term(term)
            if key in seen:
                errs.append(f"design.md:{i}: дубликат термина «{term}» в глоссарии (уже в строке {seen[key]})")
            else:
                seen[key] = i
            val = cells[k_val] if k_val < len(cells) else ""
            if val.strip() in EMPTY_CELLS:
                errs.append(f"design.md:{i}: у термина «{term}» пустое значение")
            if k_st is not None:
                st = cells[k_st].strip().lower() if k_st < len(cells) else ""
                if st not in BLOCK_STATUSES:
                    errs.append(f"design.md:{i}: у термина «{term}» статус «{cells[k_st].strip() if k_st < len(cells) else ''}» "
                                f"не из {' | '.join(BLOCK_STATUSES)}")


def check_block_bases(defs, master_root, errs, warns):
    """Новый формат: блоки DEC/DM/CON/DIA сверяются с master (openspec/specs) по статусу.
    Блок, совпадающий с master (хеш тела без полей Статус / База / Изменение), считается уже синхронизированным.
    Иначе: new не должен быть занят, changed требует **База:** = хеш блока в master, removed должен там существовать.
    Тела блоков с матрицей не сверяются; EX статуса не имеет и переносится как новый блок."""
    master = master_block_hashes(master_root) if master_root.is_dir() else None
    for did, d in sorted(defs.items()):
        kind = did.split("-")[0]
        where = f"{d['doc']}:{d['line']}"
        found = (master or {}).get(did, [])
        same = bool(found) and digest(d["body"].splitlines()) == found[0][3]
        if kind == "EX":  # у примеров статуса нет: переносятся в master как новые блоки
            if found and not same:
                warns.append(f"{where}: пример {did} уже есть в master ({found[0][0]}/{found[0][1]}): "
                             f"пример добавляется как новый блок - не переиспользуй ID")
            continue
        if kind not in STATUS_KINDS:
            continue
        m = BLOCK_STATUS.search(d["body"])
        if not m:
            continue  # WARNING о поле «Статус» уже выдан
        st = re.match(r"(new|changed|removed)\b", m.group(1).strip().lower())
        if not st:
            continue  # недопустимый статус уже в ошибках
        st = st.group(1)
        if st == "new":
            if found and not same:
                errs.append(f"{where}: блок {did} со статусом new уже есть в master ({found[0][0]}/{found[0][1]}): "
                            f"не переиспользуй ID; изменение существующего блока - статус changed")
            continue
        if st == "removed":
            if master is not None and not found:
                warns.append(f"{where}: блок {did} со статусом removed в master не найден (возможно, уже удалён)")
            continue
        if not found:
            errs.append(f"{where}: блок {did} со статусом changed не найден в master (openspec/specs/*/decisions.md|contracts.md|"
                        f"data-model.md|diagrams.md): статус changed заменяет существующий блок, новый - статус new")
            continue
        if same:
            continue  # delta уже перенесена в master (тело блока совпадает)
        bm = BLOCK_BASE.search(d["body"])
        line = d["line"] + d["body"][:m.start()].count("\n") + 1
        if not bm:
            errs.append(f"{d['doc']}:{d['line']}: у блока {did} со статусом changed нет **База:** (хеш блока в master): "
                        f"python3 openspec/scripts/trace-check.py --base-hash {found[0][0]} {did}")
        elif bm.group(1) != found[0][3]:
            errs.append(f"{d['doc']}:{line}: блок {did} в master изменился после создания delta (База {bm.group(1)}, сейчас {found[0][3]}): "
                        f"перебазируй - перечитай блок в openspec/specs/{found[0][0]}/{found[0][1]} и обнови **База:**")


def check_master_glossary(text, errs):
    """Master-глоссарий (openspec/specs/glossary.md): таблица «Термин | Значение», термин и значение заполнены,
    дублей термина нет; строка «Не применимо: причина» допустима вместо таблицы. Возвращает число терминов."""
    seen, n = {}, 0
    for i, line in enumerate(text.splitlines(), 1):
        clean = re.sub(r"`[^`]*`|<!--.*?-->", " ", line)
        if PLACEHOLDER.search(clean):
            errs.append(f"glossary.md:{i}: остался плейсхолдер шаблона: {line.strip()[:80]}")
    found = False
    for t in trace_tables(text):
        hline, header = t[0]
        low = [col_low(c) for c in header]
        if not low or not low[0].startswith("термин"):
            continue
        found = True
        k_val = next((k for k, c in enumerate(low) if c.startswith(("значен", "определен"))), 1)
        for i, cells in t[1:]:
            if not any(c.strip() for c in cells):
                continue  # пустая строка шаблона
            cells = cells + [""] * (len(header) - len(cells))
            term = cells[0].strip()
            if not term:
                errs.append(f"glossary.md:{i}: пустой термин")
                continue
            key = norm_term(term)
            if key in seen:
                errs.append(f"glossary.md:{i}: дубликат термина «{term}» (уже в строке {seen[key]})")
            else:
                seen[key] = i
            n += 1
            val = cells[k_val] if 0 < k_val < len(cells) else ""
            if val.strip() in EMPTY_CELLS:
                errs.append(f"glossary.md:{i}: у термина «{term}» пустое значение")
    if not found and not re.search(r"Не применимо\s*:", text):
        errs.append("glossary.md: нет таблицы терминов «Термин | Значение» (или строки «Не применимо: причина»)")
    return n


def check_master(master_root, errs, warns):
    """Проверка master (openspec/specs): общий глоссарий, мастер-матрица каждой capability и блоки DEC/DM/CON/EX/DIA.
    Ошибки: потерянные/несуществующие ссылки, дубли ID блоков и терминов, REQ вне мастер-матрицы, матрица без разбора.
    Предупреждения: нет глоссария или traceability.md у capability, блок-сирота, блок не в своём каталоге или файле,
    блок в матрицах нескольких capability. Возвращает сводку."""
    stats = {"capabilities": 0, "requirements": 0, "blocks": 0, "matrix_rows": 0, "terms": 0}
    if not master_root.is_dir():
        errs.append(f"master: нет каталога {master_root}")
        return stats
    for fn in MASTER_BLOCK_DOCS + ("traceability.md",):
        if (master_root / fn).is_file():
            warns.append(f"master: {fn} лежит в корне {master_root}: блоки и матрица master ведутся в каталоге capability")
    glossary = master_root / "glossary.md"
    if not glossary.is_file():
        warns.append(f"master: нет {master_root / 'glossary.md'} (общий глоссарий проекта: его пополняет sync)")
    else:
        stats["terms"] = check_master_glossary(glossary.read_text(encoding="utf-8"), errs)

    blocks = master_block_hashes(master_root)
    stats["blocks"] = len(blocks)
    for did, places in sorted(blocks.items()):
        if len(places) > 1:
            where = "; ".join(f"{c}/{f}:{l}" for c, f, l, _ in places)
            errs.append(f"master: блок {did} объявлен несколько раз ({where}): ID блока должен быть ровно в одном файле master")
        for cap, fn, line, _ in places:
            allowed = allowed_block_files(did)
            if fn not in allowed:
                if did.startswith("DIA-"):
                    if did.rsplit("-", 1)[-1] == "001":
                        warns.append(f"master: {cap}/{fn}:{line}: блок {did} лежит не в своём файле: "
                                     f"диаграмма DIA-001 (ER-диаграмма) должна лежать в data-model.md или diagrams.md")
                    else:
                        warns.append(f"master: {cap}/{fn}:{line}: блок {did} лежит не в своём файле: диаграмма DIA с номером > 001 "
                                     f"допустима только в diagrams.md")
                else:
                    warns.append(f"master: {cap}/{fn}:{line}: блок {did} лежит не в своём файле "
                                 f"(ожидается {' или '.join(allowed)})")
    ref_caps = {}  # ID блока -> capability, в мастер-матрицах которых он указан

    for cap, cdir in master_caps(master_root):
        stats["capabilities"] += 1
        reqs = set()
        sp = cdir / "spec.md"
        if sp.is_file():
            lines = sp.read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(lines):
                m = re.match(r"^###\s+Requirement:\s*(.+)", line)
                if not m:
                    continue
                name, rid, j = m.group(1).strip(), None, i + 1
                while j < len(lines) and not re.match(r"^#{2,3}\s", lines[j]):
                    mm = re.search(r"\*\*ID:\*\*\s*(" + REQ + ")", lines[j])
                    if mm and rid is None:
                        rid = mm.group(1)
                    j += 1
                if rid is None:
                    errs.append(f"master: {cap}/spec.md:{i + 1}: требование «{name}» без **ID:** (ID ведётся в master)")
                    continue
                new_id = r"REQ-" + re.escape(norm(cap)) + r"-[a-z0-9][a-z0-9-]*-\d{3}"
                old_id = r"REQ-" + re.escape(norm(cap)) + r"-\d{3}"
                if not (re.fullmatch(new_id, rid) or re.fullmatch(old_id, rid)):
                    errs.append(f"master: {cap}/spec.md:{i + 1}: ID {rid} должен иметь вид REQ-{norm(cap)}-<feature>-NNN "
                                f"(новый) или REQ-{norm(cap)}-NNN (старый ID существующего требования)")
                if rid in reqs:
                    errs.append(f"master: {cap}/spec.md:{i + 1}: дубликат ID {rid}")
                reqs.add(rid)
        stats["requirements"] += len(reqs)

        tr = cdir / "traceability.md"
        if not tr.is_file():
            block_files = [fn for fn in MASTER_BLOCK_DOCS if (cdir / fn).is_file()]
            if block_files:
                errs.append(f"master: {cap}: есть {', '.join(block_files)}, но нет traceability.md (мастер-матрицы) - "
                            f"блоки не привязаны к требованиям")
            elif sp.is_file():
                warns.append(f"master: {cap}: нет traceability.md (мастер-матрица; её ведёт sync)")
            continue
        matrix = None
        for t in trace_tables(tr.read_text(encoding="utf-8")):
            hline, header = t[0]
            roles = header_roles(header)
            if "req" not in roles or not any(r in ("dec", "con", "dm", "dia") for r in roles):
                continue  # не мастер-матрица (например, примечания)
            if matrix is not None:
                errs.append(f"master: {cap}/traceability.md:{hline}: лишняя мастер-матрица: в файле должна быть одна")
                continue
            matrix = t
            bad = [c for c, r in zip(header, roles) if r not in MASTER_ROLES]
            if bad:
                errs.append(f"master: {cap}/traceability.md:{hline}: колонки не из мастер-матрицы: "
                            f"{', '.join('«' + c + '»' for c in bad)} (допустимы: "
                            f"{', '.join('«' + MASTER_ROLE_TITLE[r] + '»' for r in MASTER_ROLES)})")
            role_map = {}
            for k, r in enumerate(roles):
                if r in MASTER_ROLES:
                    if r in role_map:
                        errs.append(f"master: {cap}/traceability.md:{hline}: две колонки «{MASTER_ROLE_TITLE[r]}»")
                    else:
                        role_map[r] = k
        if matrix is None:
            errs.append(f"master: {cap}/traceability.md: нет мастер-матрицы (таблица с колонками "
                        f"{', '.join('«' + MASTER_ROLE_TITLE[r] + '»' for r in MASTER_ROLES)}; сверяй с шаблоном sync)")
            continue
        header, listed = matrix[0][1], set()
        for i, cells in matrix[1:]:
            where = f"{cap}/traceability.md:{i}"
            if len(cells) > len(header):
                errs.append(f"{where}: в строке больше ячеек, чем в заголовке таблицы")
                cells = cells[:len(header)]
            cells = cells + [""] * (len(header) - len(cells))
            if all(c in EMPTY_CELLS for c in cells):
                continue  # строка-заполнитель
            rid = cells[role_map["req"]]
            if not re.fullmatch(REQ, rid):
                errs.append(f"{where}: в колонке «Требование» нет ID требования: «{rid}»")
                continue
            if rid not in reqs:
                errs.append(f"{where}: {rid} нет в {cap}/spec.md")
            else:
                listed.add(rid)
            stats["matrix_rows"] += 1
            for role, k in role_map.items():
                if role == "req":
                    continue
                for o in sorted(set(re.findall(OTHER, cells[k]))):
                    if o not in blocks:
                        errs.append(f"{where}: {rid}: ссылка на несуществующий блок {o} "
                                    f"(нет в {'/'.join(MASTER_BLOCK_DOCS)} capability)")
                        continue
                    if role in ("dec", "con", "dm", "dia"):
                        ref_caps.setdefault(o, set()).add(cap)
                        if KIND_ROLE[o.split("-")[0]] != role:
                            errs.append(f"{where}: {rid}: {o} указан в колонке «{MASTER_ROLE_TITLE[role]}», "
                                        f"а относится к колонке «{MASTER_ROLE_TITLE[KIND_ROLE[o.split('-')[0]]]}»")
                for r2 in sorted(set(re.findall(REQ, cells[k]))):
                    if r2 not in reqs:
                        errs.append(f"{where}: {rid}: ссылка на требование {r2}, которого нет в {cap}/spec.md")
        for rid in sorted(reqs - listed):
            errs.append(f"master: {cap}: требование {rid} не указано в мастер-матрице ({cap}/traceability.md)")

    for did, places in sorted(blocks.items()):
        where = f"{places[0][0]}/{places[0][1]}:{places[0][2]}"
        caps = ref_caps.get(did, set())
        if not caps:
            warns.append(f"master: блок {did} ({where}) не указан ни в одной мастер-матрице (сирота)")
            continue
        if len(caps) > 1:
            warns.append(f"master: блок {did} ({where}) указан в мастер-матрицах нескольких capability "
                         f"({', '.join(sorted(caps))}): он должен относиться к одной capability")
        if not {c for c, _, _, _ in places} & caps:
            warns.append(f"master: блок {did} лежит в {where}, а указан в мастер-матрице {', '.join(sorted(caps))}: "
                         f"перенеси блок в каталог capability, которая на него ссылается")
    return stats


def check_matrix_old(trace, tasks, tasks_t, texts, req_ids, removed, defs, require_verified, errs, warns):
    """Старый формат: скобки с ID в задачах и ссылки в телах блоков сверяются с матрицей. Возвращает число строк матрицы."""
    trace_reqs = {base_req(x) for x in re.findall(REQ, trace)}
    trace_ids = set(re.findall(OTHER, trace))
    task_reqs = {base_req(x) for x in re.findall(REQ, tasks_t)}
    task_scen = set(re.findall(SC, tasks_t))
    for i, line in enumerate(tasks_t.splitlines(), 1):
        m = TASK_LINE.match(line)
        if m and not re.search(REQ + "|" + r"DEC-\d{3}", m.group(2)):
            warns.append(f"tasks.md:{i}: задача {m.group(1)} без ссылки на REQ или DEC")

    # --- покрытие
    for rid, b in req_ids.items():
        if "traceability.md" in texts and rid not in trace_reqs:
            errs.append(f"{b['where']}: {rid} отсутствует в traceability.md")
        if "tasks.md" in texts and rid not in task_reqs:
            errs.append(f"{b['where']}: {rid} не покрыт ни одной задачей")
        for s in b["scenarios"]:
            if "tasks.md" in texts and s not in task_scen:
                warns.append(f"{b['where']}: сценарий {s} не упомянут в задачах (нужна тестовая задача)")
    for rid in removed:
        if rid not in trace_reqs:
            warns.append(f"{rid} (REMOVED) отсутствует в traceability.md")
    for did, d in defs.items():
        if "traceability.md" in texts and did not in trace_ids:
            errs.append(f"{d['doc']}:{d['line']}: {did} не упомянут в traceability.md (сирота)")
        if not re.search(REQ, d["body"]):
            warns.append(f"{d['doc']}:{d['line']}: {did} не ссылается ни на одно REQ")

    # --- строки матрицы
    idx, rows = None, 0
    for i, line in enumerate(trace.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        low = [c.lower() for c in cells]
        if cells and cells[0] == "REQ" and any(c.startswith("статус") for c in low):
            idx = {"sc": next((k for k, c in enumerate(low) if c.startswith("сценар")), None),
                   "tasks": next((k for k, c in enumerate(low) if c.startswith("задач")), None),
                   "status": next(k for k, c in enumerate(low) if c.startswith("статус"))}
            continue
        if not cells or not re.fullmatch(REQ, cells[0]) or idx is None:
            continue
        rid, rows = cells[0], rows + 1
        where = f"traceability.md:{i}"
        if rid not in req_ids and rid not in removed:
            continue  # ссылка на неизвестный REQ уже в ошибках
        st = cells[idx["status"]].lower() if idx["status"] < len(cells) else ""
        if st not in STATUSES:
            errs.append(f"{where}: {rid}: статус «{st}» не из {sorted(STATUSES)}")
        elif require_verified and st != "verified" and rid in req_ids:
            errs.append(f"{where}: {rid}: статус {st}, требуется verified")
        for o in set(re.findall(OTHER, line)):
            if o in defs and rid not in {base_req(x) for x in re.findall(REQ, defs[o]["body"])}:
                warns.append(f"{where}: {o} указан для {rid}, но в его описании нет ссылки на {rid}")
        if idx["tasks"] is not None and idx["tasks"] < len(cells) and rid in req_ids:
            for n in re.findall(r"\b\d+(?:\.\d+)+\b", cells[idx["tasks"]]):
                if n not in tasks:
                    errs.append(f"{where}: {rid}: задача {n} не найдена в tasks.md")
                elif rid not in {base_req(x) for x in re.findall(REQ, tasks[n])}:
                    warns.append(f"{where}: задача {n} указана для {rid}, но не ссылается на него")
        if idx["sc"] is not None and idx["sc"] < len(cells) and rid in req_ids:
            listed = set(re.findall(r"S\d+", cells[idx["sc"]]))
            actual = {s.split(".")[-1] for s in req_ids[rid]["scenarios"]}
            for s in sorted(listed - actual):
                errs.append(f"{where}: {rid}: сценария {s} нет в спецификации")
            for s in sorted(actual - listed):
                warns.append(f"{where}: {rid}: сценарий {s} не указан в матрице")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("change", nargs="?", help="путь к каталогу change: openspec/changes/<name>")
    ap.add_argument("--master", metavar="DIR", help="каталог master (openspec/specs): проверить его (без change) "
                                                   "или сверять блоки change с ним (по умолчанию - openspec/specs рядом с change)")
    ap.add_argument("--base-hash", nargs=2, metavar=("CAP", "ИМЯ"), help="напечатать хеш требования или ID блока в master и выйти")
    ap.add_argument("--specs-dir", default="openspec/specs", help="каталог основных спек (для --base-hash)")
    ap.add_argument("--strict", action="store_true", help="предупреждения считать ошибками")
    ap.add_argument("--require-verified", action="store_true", help="все REQ в матрице должны быть verified")
    ap.add_argument("--json", action="store_true", help="вывод в JSON")
    a = ap.parse_args()
    if a.base_hash:
        cap, name = a.base_hash
        base_dir = Path(a.specs_dir) / cap
        if re.fullmatch(OTHER, name):  # блок DEC/DM/CON/DIA в master-файле capability
            for fn in MASTER_BLOCK_DOCS:
                f = base_dir / fn
                if f.is_file():
                    for did, _, h in block_entries(f.read_text(encoding="utf-8")):
                        if did == name:
                            print(h)
                            return 0
            print(f"В {base_dir}/{{{','.join(MASTER_BLOCK_DOCS)}}} нет блока «{name}»", file=sys.stderr)
            return 2
        sp = base_dir / "spec.md"
        if not sp.is_file():
            print(f"Нет основной спеки: {sp}", file=sys.stderr)
            return 2
        for _, n, h in req_hashes(sp.read_text(encoding="utf-8")):
            if n == name:
                print(h)
                return 0
        print(f"В {sp} нет требования «{name}»", file=sys.stderr)
        return 2
    if not a.change and a.master:  # проверка самого master
        errs, warns = [], []
        mstats = check_master(Path(a.master), errs, warns)
        failed = bool(errs) or (a.strict and bool(warns))
        if a.json:
            print(json.dumps({"ok": not failed, "errors": errs, "warnings": warns, "stats": mstats},
                             ensure_ascii=False, indent=2))
        else:
            for e in errs:
                print("ERROR  ", e)
            for w in warns:
                print("WARNING", w)
            print(f"\nMaster {a.master}: capability: {mstats['capabilities']}, требований: {mstats['requirements']}, "
                  f"блоков: {mstats['blocks']}, строк мастер-матрицы: {mstats['matrix_rows']}, терминов: {mstats['terms']}")
            print(f"Итог: {'ОШИБКИ' if failed else 'OK'} (ошибок: {len(errs)}, предупреждений: {len(warns)})")
        return 1 if failed else 0
    if not a.change:
        ap.print_usage(sys.stderr)
        return 2
    change = Path(a.change)
    if not change.is_dir():
        print(f"Нет каталога: {change}", file=sys.stderr)
        return 2
    if a.master and not Path(a.master).is_dir():
        print(f"Нет каталога master: {a.master}", file=sys.stderr)
        return 2
    errs, warns = [], []

    texts, matrix_err_pos = {}, None
    for name in ALL_DOCS:
        p = change / name
        if p.exists():
            texts[name] = p.read_text(encoding="utf-8")
        elif name == "traceability.md":
            matrix_err_pos = len(errs)  # сообщение об отсутствии матрицы зависит от формата change - см. ниже
        else:
            errs.append(f"{name}: артефакт отсутствует (создай его или запиши «Не применимо: причина»)")

    # --- specs этого change
    blocks, spec_files = [], sorted((change / "specs").rglob("*.md")) if (change / "specs").is_dir() else []
    meta = change / ".openspec.yaml"
    skip_specs = meta.exists() and bool(re.search(r"^skip_specs:\s*true", meta.read_text(encoding="utf-8"), re.M))
    if not spec_files:
        (warns if skip_specs else errs).append("specs/: нет ни одного файла спецификации" + (" (skip_specs)" if skip_specs else ""))
    renames, dhash = [], {}
    for sp in spec_files:
        blocks += parse_spec(sp, change, errs, warns, renames)
        cap_ = sp.parent.relative_to(change / "specs").as_posix()
        for sec, n, h in req_hashes(sp.read_text(encoding="utf-8")):
            dhash[(cap_, sec, n)] = h
    # --- идентификаторы: эпик / фича / задача аналитика (первая строка каждого артефакта и каждого spec.md)
    idrec, feat = {}, ""
    docs = list(texts.items()) + [(sp.relative_to(change).as_posix(), sp.read_text(encoding="utf-8")) for sp in spec_files]
    for label, txt in docs:
        vals, legacy, missing = read_ids(txt)
        if missing:
            errs.append(f"{label}: в начале файла нет строк: {', '.join(missing)} "
                        f"(нужны три отдельные строки: - **Эпик:** …, - **Фича:** …, - **Задача аналитика:** …)")
            continue
        if legacy:
            warns.append(f"{label}: идентификаторы записаны в одну строку - разнеси их на три отдельные строки")
        if any(not v or "<" in v or ">" in v for v in vals):
            errs.append(f"{label}: идентификаторы не заполнены: {' | '.join(vals)}")
            continue
        idrec[label] = vals
    if idrec:
        ref_label = "proposal.md" if "proposal.md" in idrec else next(iter(idrec))
        ref = idrec[ref_label]
        for label, vals in idrec.items():
            if vals != ref:
                errs.append(f"{label}: идентификаторы ({' | '.join(vals)}) отличаются от {ref_label} ({' | '.join(ref)})")
        feat = norm(ref[1])
        nm = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", change.resolve().name)
        if feat and not (nm == feat or nm.startswith(feat + "-")):
            errs.append(f"имя change «{change.resolve().name}» должно начинаться с номера фичи «{feat}-»")

    # --- intent: исходный запрос пользователя (intent/intent.md); бизнес-анализ (intent/analysis.md) проверяется ниже, по формату change
    ref_ids = idrec.get("proposal.md", next(iter(idrec.values()), None))
    intent_warn_pos = len(warns)
    ip = change / "intent" / "intent.md"
    if not ip.is_file():
        warns.append("intent/intent.md: нет файла с исходным запросом пользователя")
    else:
        itxt = ip.read_text(encoding="utf-8")
        ivals, _, imissing = read_ids(itxt)
        if imissing:
            errs.append(f"intent/intent.md: в начале файла нет строк: {', '.join(imissing)}")
        elif idrec and ivals != ref_ids:
            errs.append(f"intent/intent.md: идентификаторы ({' | '.join(ivals)}) отличаются от артефактов")
        if not re.search(r"^>\s*\S", itxt, re.M):
            errs.append("intent/intent.md: нет текста запроса (цитата после `## Intent`)")
    anp = change / "intent" / "analysis.md"
    atxt = anp.read_text(encoding="utf-8") if anp.is_file() else None

    # --- режим baseline: описание существующего кода (только ADDED, у каждого требования указан источник в коде)
    pr = texts.get("proposal.md", "")
    baseline_mode = bool(re.search(r"^\*\*Режим:\*\*\s*baseline\b", pr, re.M))
    if baseline_mode:
        for b in blocks:
            if b["section"] != "ADDED":
                errs.append(f"{b['where']}: в режиме baseline допустим только ADDED («{b['name']}» в {b['section']})")
            elif not b["src"] or not re.search(r"[\w./-]+\.\w+", b["src"]) or "<" in b["src"]:
                errs.append(f"{b['where']}: режим baseline: у требования «{b['name']}» нет **Источник:** (путь к коду, например src/Orders.java:42)")

    req_ids, scen_ids, removed = {}, set(), set()
    for b in blocks:
        if not b["id"]:
            (errs if b["section"] != "REMOVED" else warns).append(f"{b['where']}: требование «{b['name']}» без **ID:**")
            continue
        if b["id"] in req_ids or b["id"] in removed:
            errs.append(f"{b['where']}: дубликат ID {b['id']}")
        if b["section"] == "REMOVED":
            removed.add(b["id"])
            continue
        req_ids[b["id"]] = b
        for s in b["scenarios"]:
            scen_ids.add(s)
            if base_req(s) != b["id"]:
                errs.append(f"{b['where']}: сценарий {s} лежит в требовании {b['id']}")
        if not b["scenarios"]:
            errs.append(f"{b['where']}: {b['id']} без сценариев")
        elif len(b["scenarios"]) == 1 and b["type"] != "NFR":
            warns.append(f"{b['where']}: {b['id']} имеет один сценарий (добавь негативный/граничный)")

    # --- main specs (существующие ID, на которые можно ссылаться); --master задаёт другой каталог master
    main_ids, main_names, main_scen, main_hash = {}, {}, set(), {}
    main_root = Path(a.master).resolve() if a.master else change.resolve().parent.parent / "specs"
    if main_root.is_dir():
        for sp in main_root.rglob("spec.md"):
            t = sp.read_text(encoding="utf-8")
            cap = sp.parent.relative_to(main_root).as_posix()
            main_scen |= set(re.findall(r"^####\s+Scenario:\s*(" + SC + ")", t, re.M))
            for _, n, h in req_hashes(t):
                main_hash.setdefault((cap, n), h)
            name = None
            for line in t.splitlines():
                m = re.match(r"^###\s+Requirement:\s*(.+)", line)
                if m:
                    name = m.group(1).strip()
                    continue
                m = re.search(r"\*\*ID:\*\*\s*(" + REQ + ")", line)
                if m and name is not None and (cap, name) not in main_names:
                    main_names[(cap, name)] = m.group(1)
                    main_ids[m.group(1)] = (cap, name)
    main_req = set(main_ids)
    # sync сопоставляет требования по имени, ID едет вместе с блоком: ID не должен «уезжать» и не должен быть занят
    for b in blocks:
        if b["id"] and b["section"] in ("ADDED", "MODIFIED"):
            owner = main_ids.get(b["id"])
            if owner and owner != (b["cap"], b["name"]):
                errs.append(f"{b['where']}: ID {b['id']} уже занят в main specs ({owner[0]}: «{owner[1]}»)")
            prev = main_names.get((b["cap"], b["name"]))
            if prev and prev != b["id"]:
                errs.append(f"{b['where']}: у требования «{b['name']}» в main specs ID {prev}, в delta {b['id']} (ID не меняется)")
    # формат ID и база MODIFIED/REMOVED: ID уникален по построению (номер фичи внутри ID), потеря правок ловится по хешу базы
    for b in blocks:
        key, mh = (b["cap"], b["name"]), main_hash.get((b["cap"], b["name"]))
        if b["section"] == "ADDED" and b["id"] and feat:
            if not re.fullmatch(r"REQ-" + re.escape(norm(b["cap"])) + "-" + re.escape(feat) + r"-\d{3}", b["id"]):
                errs.append(f"{b['where']}: ID {b['id']} должен иметь вид REQ-{norm(b['cap'])}-{feat}-NNN "
                            f"(номер фичи входит в ID, чтобы параллельные фичи не пересекались)")
        elif b["section"] == "MODIFIED" and b["id"] and feat and key not in main_names and mh is None:
            pass  # отсутствие в main specs - ошибка ниже
        elif b["section"] == "MODIFIED" and b["id"] and feat and not main_names.get(key):
            if not re.fullmatch(r"REQ-" + re.escape(norm(b["cap"])) + "-" + re.escape(feat) + r"-\d{3}", b["id"]):
                errs.append(f"{b['where']}: у требования в main specs нет ID, новый ID должен иметь вид REQ-{norm(b['cap'])}-{feat}-NNN")
        if b["section"] in ("MODIFIED", "REMOVED"):
            if mh is None:
                if b["section"] == "MODIFIED":
                    errs.append(f"{b['where']}: MODIFIED «{b['name']}»: такого требования нет в main specs (имя дословно, как в openspec/specs/{b['cap']}/spec.md)")
                else:
                    warns.append(f"{b['where']}: REMOVED «{b['name']}»: в main specs требования уже нет (возможно, sync выполнен)")
                continue
            if b["section"] == "MODIFIED" and dhash.get((b["cap"], "MODIFIED", b["name"])) == mh:
                continue  # delta совпадает с main specs: уже синхронизировано
            if not b["base"]:
                errs.append(f"{b['where']}: нет **База:** (хеш требования в main specs): "
                            f"python3 openspec/scripts/trace-check.py --base-hash {b['cap']} \"{b['name']}\"")
            elif b["base"] != mh:
                errs.append(f"{b['where']}: main specs изменились после создания delta (База {b['base']}, сейчас {mh}): "
                            f"перебазируй - перечитай «{b['name']}» в openspec/specs/{b['cap']}/spec.md, перенеси свои правки и обнови **База:**")
    for r in renames:
        if r["to"] is None:
            errs.append(f"{r['where']}: RENAMED: у FROM «{r['from']}» нет пары TO")
        elif (r["cap"], r["from"]) not in main_hash and (r["cap"], r["to"]) not in main_hash:
            errs.append(f"{r['where']}: RENAMED: требования «{r['from']}» нет в main specs {r['cap']}")
    known_req = set(req_ids) | removed | main_req
    known_scen = scen_ids | main_scen

    # --- определения DEC/DM/CON/EX/DIA (заголовки) и их тела
    defs = {}
    for doc in DEF_DOCS:
        t = texts.get(doc)
        if t is None:
            continue
        lines = t.splitlines()
        found = False
        for i, line in enumerate(lines):
            m = re.match(r"^(#{2,4})\s+(" + OTHER + ")", line)
            if not m:
                continue
            found = True
            level, did = len(m.group(1)), m.group(2)
            j = i + 1
            while j < len(lines):
                h = re.match(r"^(#{1,6})\s", lines[j])
                if h and len(h.group(1)) <= level:
                    break
                j += 1
            body = "\n".join(lines[i + 1:j])
            if did in defs:
                errs.append(f"{doc}:{i + 1}: дубликат ID {did}")
            defs[did] = {"doc": doc, "line": i + 1, "body": body}
        if not found and not re.search(r"Не применимо", t):
            warns.append(f"{doc}: нет ни одного ID и нет строки «Не применимо: причина»")

    # --- ссылки: все ID должны существовать; плейсхолдеры
    for name, t in texts.items():
        for i, line in enumerate(t.splitlines(), 1):
            if PLACEHOLDER.search(line):
                errs.append(f"{name}:{i}: остался плейсхолдер шаблона: {line.strip()[:80]}")
            clean = re.sub(r"^(#{2,4}\s+)" + OTHER, r"\1", line)
            for r in set(re.findall(REQ, clean)):
                if r not in known_req:
                    errs.append(f"{name}:{i}: ссылка на несуществующее требование {r}")
            for s in set(re.findall(SC, clean)):
                if s not in known_scen:
                    errs.append(f"{name}:{i}: ссылка на несуществующий сценарий {s}")
            for o in set(re.findall(OTHER, clean)):
                if o not in defs:
                    errs.append(f"{name}:{i}: ссылка на неопределённый артефакт {o}")

    # плейсхолдеры в телах specs/**/spec.md; строки **ID:** и **База:** не проверяются: <...> - часть формата ID/хеша
    for sp in spec_files:
        rel = sp.relative_to(change).as_posix()
        for i, line in enumerate(sp.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\*\*(?:ID|База):\*\*", line):
                continue
            if PLACEHOLDER.search(line) or ANALYSIS_PLACEHOLDER.search(line):
                errs.append(f"{rel}:{i}: остался плейсхолдер шаблона: {line.strip()[:80]}")

    # --- формат change: new - матрица нового формата (или его признаки без матрицы); old - матрица старого вида
    # (без матрицы - по отсутствию признаков нового); unknown без признаков нового проверяется старой логикой
    trace, tasks_t = texts.get("traceability.md", ""), texts.get("tasks.md", "")
    tasks = read_tasks(tasks_t)
    fmt = matrix_format(trace) if "traceability.md" in texts else "unknown"
    new_format = fmt == "new" or (fmt == "unknown" and looks_new_format(texts, trace, tasks, tasks_t))
    old_checks = fmt == "old" or (fmt == "unknown" and not new_format)
    if new_format and fmt != "new":
        # нового формата без распознанной матрицы: одна ошибка про матрицу, сообщения старого формата не выдаются
        errs.insert(matrix_err_pos if matrix_err_pos is not None else 0, matrix_missing_message(trace, "traceability.md" in texts))
    elif matrix_err_pos is not None:
        errs.insert(matrix_err_pos, "traceability.md: артефакт отсутствует (создай его или запиши «Не применимо: причина»)")
    if old_checks and tasks_t and not tasks:
        errs.append("tasks.md: нет ни одной задачи в формате «- [ ] N.M Описание [REQ-...]»")
    if new_format:
        for i, line in enumerate(tasks_t.splitlines(), 1):
            if BRACKET_ID.search(line):
                warns.append(f"tasks.md:{i}: остались скобки с ID ({line.strip()[:80]}): в новом формате связь задач "
                             f"с требованиями задаётся только в traceability.md")

    rows, stories = 0, {}
    if new_format:
        # intent/analysis.md и колонка историй - часть нового формата; в старом формате и в режиме baseline файл необязателен (предупреждение)
        if atxt is None and baseline_mode:
            warns.insert(intent_warn_pos, f"{ANALYSIS_FILE}: нет файла с бизнес-анализом (в режиме baseline не обязателен)")
        else:
            stories = check_analysis(atxt, ref_ids, feat, errs)
        # без распознанной матрицы выдаётся только ошибка о ней (и остатки старого формата в телах блоков)
        if fmt == "new":
            st = check_matrix_new(trace, tasks, req_ids, a.require_verified, errs, warns)
            rows = st["rows"]
            if not st["header_failed"] and st["us_ready"]:
                check_story_coverage(stories, st["used_stories"], errs)
            check_new_format_coverage(st, tasks, req_ids, removed, defs, feat, errs, warns)
        check_new_format_leftovers(defs, errs, warns)
        check_glossary_change(texts.get("design.md"), errs, warns)
        check_block_bases(defs, main_root, errs, warns)
        if atxt is not None:  # без файла достаточно сообщения о нём
            check_story_refs(list(texts.items()) + [(ANALYSIS_FILE, atxt)], stories, errs)
    elif old_checks:
        rows = check_matrix_old(trace, tasks, tasks_t, texts, req_ids, removed, defs, a.require_verified, errs, warns)

    stats = {"requirements": len(req_ids), "scenarios": len(scen_ids), "artifacts": len(defs),
             "tasks": len(tasks), "matrix_rows": rows}
    if new_format:  # в старом формате выход не меняется: бизнес-анализ - часть только нового формата
        stats["user_stories"] = len(stories)
    failed = bool(errs) or (a.strict and bool(warns))
    if a.json:
        print(json.dumps({"ok": not failed, "format": fmt, "errors": errs, "warnings": warns, "stats": stats},
                         ensure_ascii=False, indent=2))
    else:
        for e in errs:
            print("ERROR  ", e)
        for w in warns:
            print("WARNING", w)
        print(f"\nФормат: {fmt}")
        print(f"Требований: {stats['requirements']}, сценариев: {stats['scenarios']}, артефактов (DEC/DM/CON/EX/DIA): "
              f"{stats['artifacts']}, задач: {stats['tasks']}, строк матрицы: {stats['matrix_rows']}"
              + (f", историй: {stats['user_stories']}" if new_format else ""))
        print(f"Итог: {'ОШИБКИ' if failed else 'OK'} (ошибок: {len(errs)}, предупреждений: {len(warns)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
