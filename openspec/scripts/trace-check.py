#!/usr/bin/env python3
"""trace-check: проверка сквозной трассировки change OpenSpec (схема sdd-plus).

Использование:
  python openspec/scripts/trace-check.py openspec/changes/<name> [--strict] [--require-verified] [--json]
  python openspec/scripts/trace-check.py --base-hash <capability> "<имя требования>" [--specs-dir openspec/specs]
    (печатает хеш требования в основной спеке: его записывают в **База:** у MODIFIED и REMOVED)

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
OTHER = r"(?:CON|DM|DIA|DEC|EX)-(?:[A-Z]+-)?\d{3}(?![A-Za-z0-9])"
DEF_DOCS = {"design.md": "DEC", "data-model.md": "DM", "contracts.md": "CON|EX", "diagrams.md": "DIA"}
ALL_DOCS = ["proposal.md", "design.md", "data-model.md", "contracts.md", "diagrams.md", "tasks.md", "traceability.md"]
STATUSES = {"planned", "implemented", "verified"}
ID_RE = re.compile(r"^>\s*\*\*Эпик:\*\*\s*(.+?)\s*·\s*\*\*Фича:\*\*\s*(.+?)\s*·\s*\*\*Задача аналитика:\*\*\s*(.+?)\s*$", re.M)


def norm(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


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
PLACEHOLDER = re.compile(r"\b(?:REQ|CON|DM|DIA|DEC|EX)-[A-Za-z-]*<|\bNNN\b")


def digest(lines):
    """Хеш блока требования: пустые строки и строка **База:** не учитываются, концевые пробелы тоже."""
    keep = [l.rstrip() for l in lines if l.strip() and not re.match(r"^\s*-\s*\*\*База:\*\*", l)]
    return hashlib.sha256("\n".join(keep).encode("utf-8")).hexdigest()[:8]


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
                errs.append(f"{rel}:{i}: сценарий без ID вида REQ-<cap>-<feat>-NNN.S<k>: «{m.group(1).strip()}»")
    return blocks


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("change", nargs="?", help="путь к каталогу change: openspec/changes/<name>")
    ap.add_argument("--base-hash", nargs=2, metavar=("CAP", "ИМЯ"), help="напечатать хеш требования в основной спеке и выйти")
    ap.add_argument("--specs-dir", default="openspec/specs", help="каталог основных спек (для --base-hash)")
    ap.add_argument("--strict", action="store_true", help="предупреждения считать ошибками")
    ap.add_argument("--require-verified", action="store_true", help="все REQ в матрице должны быть verified")
    ap.add_argument("--json", action="store_true", help="вывод в JSON")
    a = ap.parse_args()
    if a.base_hash:
        cap, name = a.base_hash
        sp = Path(a.specs_dir) / cap / "spec.md"
        if not sp.is_file():
            print(f"Нет основной спеки: {sp}", file=sys.stderr)
            return 2
        for _, n, h in req_hashes(sp.read_text(encoding="utf-8")):
            if n == name:
                print(h)
                return 0
        print(f"В {sp} нет требования «{name}»", file=sys.stderr)
        return 2
    if not a.change:
        ap.print_usage(sys.stderr)
        return 2
    change = Path(a.change)
    if not change.is_dir():
        print(f"Нет каталога: {change}", file=sys.stderr)
        return 2
    errs, warns = [], []

    texts = {}
    for name in ALL_DOCS:
        p = change / name
        if p.exists():
            texts[name] = p.read_text(encoding="utf-8")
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

    # --- intent: исходный запрос пользователя (intent/intent.md)
    ip = change / "intent" / "intent.md"
    if not ip.is_file():
        warns.append("intent/intent.md: нет файла с исходным запросом пользователя")
    else:
        itxt = ip.read_text(encoding="utf-8")
        ivals, _, imissing = read_ids(itxt)
        if imissing:
            errs.append(f"intent/intent.md: в начале файла нет строк: {', '.join(imissing)}")
        elif idrec and ivals != idrec.get("proposal.md", next(iter(idrec.values()))):
            errs.append(f"intent/intent.md: идентификаторы ({' | '.join(ivals)}) отличаются от артефактов")
        if not re.search(r"^>\s*\S", itxt, re.M):
            errs.append("intent/intent.md: нет текста запроса (цитата после `## Intent`)")

    # --- режим baseline: описание существующего кода (только ADDED, у каждого требования указан источник в коде)
    pr = texts.get("proposal.md", "")
    if re.search(r"^\*\*Режим:\*\*\s*baseline\b", pr, re.M):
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

    # --- main specs (существующие ID, на которые можно ссылаться)
    main_ids, main_names, main_scen, main_hash = {}, {}, set(), {}
    main_root = change.resolve().parent.parent / "specs"
    if main_root.is_dir():
        for sp in main_root.rglob("*.md"):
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

    trace, tasks_t = texts.get("traceability.md", ""), texts.get("tasks.md", "")
    trace_ids = set(re.findall(OTHER, trace))
    trace_reqs = {base_req(x) for x in re.findall(REQ, trace)}

    # --- задачи
    tasks = {}
    for i, line in enumerate(tasks_t.splitlines(), 1):
        m = re.match(r"^\s*-\s*\[[ xX]\]\s+(\d+(?:\.\d+)*)\s+(.*)", line)
        if m:
            tasks[m.group(1)] = m.group(2)
            if not re.search(REQ + "|" + r"DEC-\d{3}", m.group(2)):
                warns.append(f"tasks.md:{i}: задача {m.group(1)} без ссылки на REQ или DEC")
    if tasks_t and not tasks:
        errs.append("tasks.md: нет ни одной задачи в формате «- [ ] N.M Описание [REQ-...]»")
    task_reqs = {base_req(x) for x in re.findall(REQ, tasks_t)}
    task_scen = set(re.findall(SC, tasks_t))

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
        elif a.require_verified and st != "verified" and rid in req_ids:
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

    stats = {"requirements": len(req_ids), "scenarios": len(scen_ids), "artifacts": len(defs),
             "tasks": len(tasks), "matrix_rows": rows}
    failed = bool(errs) or (a.strict and bool(warns))
    if a.json:
        print(json.dumps({"ok": not failed, "errors": errs, "warnings": warns, "stats": stats},
                         ensure_ascii=False, indent=2))
    else:
        for e in errs:
            print("ERROR  ", e)
        for w in warns:
            print("WARNING", w)
        print(f"\nТребований: {stats['requirements']}, сценариев: {stats['scenarios']}, артефактов (DEC/DM/CON/EX/DIA): "
              f"{stats['artifacts']}, задач: {stats['tasks']}, строк матрицы: {stats['matrix_rows']}")
        print(f"Итог: {'ОШИБКИ' if failed else 'OK'} (ошибок: {len(errs)}, предупреждений: {len(warns)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
