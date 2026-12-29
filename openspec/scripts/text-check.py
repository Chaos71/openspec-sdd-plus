#!/usr/bin/env python3
"""text-check: механические проверки текста артефактов change.

  python openspec/scripts/text-check.py openspec/changes/<name> [--spell] [--dict ru_RU,en_US] [--allow файл] [--strict] [--json]

Проверяет: незакрытые блоки кода (ERROR); дубли и почти-дубли предложений внутри change; повторы слов («не не»; для слов длиной от двух букв);
слова со смешением кириллицы и латиницы (подмена букв); расплывчатые формулировки в specs, критериях успеха и бизнес-анализе
(цель и критерии приёмки историй); с флагом --spell - орфографию через hunspell или aspell, если они установлены.

Файлы артефактов, specs и intent/analysis.md; intent/intent.md не проверяется (дословная цитата запроса пользователя).

Находки - кандидаты на проверку человеком или агентом, а не вердикт. Только стандартная библиотека Python 3.8+.
Код выхода: 0 - ERROR нет; 1 - есть ERROR (или WARNING при --strict); 2 - неверные аргументы.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

DOCS = ["proposal.md", "design.md", "data-model.md", "contracts.md", "diagrams.md", "tasks.md", "traceability.md",
        "intent/analysis.md"]  # intent/intent.md не входит: это цитата запроса пользователя
ANALYSIS = "intent/analysis.md"
ID_TOKEN = re.compile(r"\b(?:REQ-[a-z0-9][a-z0-9-]*-\d{3}(?:\.S\d+)?|"
                      r"(?:CON|DM|DIA|DEC|EX)-(?:[A-Z]+-)?(?:[a-z0-9][a-z0-9-]*-)?\d{3}|"
                      r"US-[a-z0-9][a-z0-9-]*-\d{3})\b")
URL = re.compile(r"https?://\S+")
INLINE_CODE = re.compile(r"`[^`\n]*`")
PLACEHOLDER = re.compile(r"<[^<>\n]{1,60}>")
LAT = re.compile(r"[A-Za-z]")
CYR = re.compile(r"[А-Яа-яЁё]")
WORD = re.compile(r"[A-Za-zА-Яа-яЁё]+")
VAGUE = re.compile(
    r"(?<![\w])(быстр\w*|корректн\w*|надёжн\w*|надежн\w*|удобн\w*|достаточн\w*|адекватн\w*|оптимальн\w*|эффективн\w*|"
    r"приемлем\w*|нормальн\w*|разумн\w*|некотор\w+|различн\w+|соответствующ\w+|по возможности|при необходимости|"
    r"как можно \w+|и т\. ?д\.?|и т\. ?п\.?|и так далее|etc\.?|fast\w*|quick\w*|reliabl\w*|user-friendly|"
    r"appropriate\w*|as needed|if necessary|and so on)(?![\w])", re.I)


def prose(text):
    """[(номер строки, строка)] вне блоков кода и HTML-комментариев; встроенный код и ссылки вырезаны."""
    out, fence, comment = [], False, False
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        cur = line
        if comment:
            if "-->" not in cur:
                continue
            cur, comment = cur.split("-->", 1)[1], False
        while "<!--" in cur:
            pre, rest = cur.split("<!--", 1)
            if "-->" in rest:
                cur = pre + rest.split("-->", 1)[1]
            else:
                cur, comment = pre, True
                break
        cur = URL.sub(" ", INLINE_CODE.sub(" ", cur))
        if cur.strip():
            out.append((i, cur))
    return out


def norm_unit(s):
    s = ID_TOKEN.sub("§", s)
    s = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", s)
    s = re.sub(r"[*_~>#|]", " ", s).lower()
    s = re.sub(r"[^\w\s§]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def units(lines):
    """Предложения и ячейки таблиц: [(норм. текст, номер строки, фрагмент)]."""
    res = []
    for i, line in lines:
        if line.lstrip().startswith("#"):
            continue
        parts = [c for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else [line]
        for part in parts:
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ«\"(\[])", part):
                n = norm_unit(sent)
                if len(n) >= 50 and len(n.split()) >= 6:
                    res.append((n, i, sent.strip()[:90]))
    return res


def read_allow(path):
    if path and Path(path).is_file():
        return {w.strip().lower() for w in Path(path).read_text(encoding="utf-8").splitlines()
                if w.strip() and not w.lstrip().startswith("#")}
    return set()


def run_spell(words, dicts):
    """Неизвестные словарю слова: (множество, сообщение об ошибке или None)."""
    data = "\n".join(sorted(words))
    h = shutil.which("hunspell")
    if h:
        r = subprocess.run([h, "-d", dicts, "-l"], input=data, capture_output=True, text=True)
        if r.returncode != 0 and not r.stdout:
            return None, f"hunspell: {r.stderr.strip()[:200] or 'ошибка запуска'}"
        return set(r.stdout.split()), None
    a = shutil.which("aspell")
    if a:
        unknown = None
        for lang in dicts.split(","):
            r = subprocess.run([a, "list", f"--lang={lang.split('_')[0]}"], input=data, capture_output=True, text=True)
            if r.returncode != 0:
                return None, f"aspell: {r.stderr.strip()[:200] or 'ошибка запуска'}"
            s = set(r.stdout.split())
            unknown = s if unknown is None else unknown & s
        return unknown or set(), None
    return None, "не найдены hunspell и aspell (орфографию проверяет агент по тексту)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("change")
    ap.add_argument("--spell", action="store_true", help="орфография через hunspell/aspell")
    ap.add_argument("--dict", default="ru_RU,en_US", help="словари (по умолчанию ru_RU,en_US)")
    ap.add_argument("--allow", help="файл со своими терминами (по умолчанию openspec/spellcheck-allow.txt)")
    ap.add_argument("--strict", action="store_true", help="WARNING считать ошибками")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-near", type=int, default=40, help="сколько почти-дублей показывать")
    a = ap.parse_args()
    change = Path(a.change)
    if not change.is_dir():
        print(f"Нет каталога: {change}", file=sys.stderr)
        return 2
    errs, warns, notes = [], [], []

    files = {}
    for n in DOCS:
        if (change / n).is_file():
            files[n] = (change / n).read_text(encoding="utf-8")
    if (change / "specs").is_dir():
        for sp in sorted((change / "specs").rglob("*.md")):
            files[sp.relative_to(change).as_posix()] = sp.read_text(encoding="utf-8")
    if not files:
        print(f"В {change} нет артефактов", file=sys.stderr)
        return 2

    all_units, lines_by_file = [], {}
    for label, text in files.items():
        if sum(1 for l in text.splitlines() if l.strip().startswith("```")) % 2:
            errs.append(f"{label}: незакрытый блок кода (нечётное число ```)")
        lines = prose(text)
        lines_by_file[label] = lines
        seen_mixed = set()
        for i, line in lines:
            clean = PLACEHOLDER.sub(" ", ID_TOKEN.sub(" ", line))
            # Слово от 2 символов: с {1,} вырезание встроенного кода в prose() даёт ложные повторы односимвольных слов:
            # «в `файл` в том же» -> «в   в» (extras/baseline-body.md), «следуй `a` и `b` и ...» -> «и   и» (patches/continue.md).
            for m in re.finditer(r"(?<![\w-])([A-Za-zА-Яа-яЁё]{2,})\s+\1(?![\w-])", clean, re.I):
                warns.append(f"{label}:{i}: повтор слова «{m.group(1)}»")
            for t in WORD.findall(clean):
                if LAT.search(t) and CYR.search(t) and (label, t) not in seen_mixed:
                    seen_mixed.add((label, t))
                    warns.append(f"{label}:{i}: слово «{t}» смешивает кириллицу и латиницу (подмена букв?)")
        for n, i, frag in units(lines):
            all_units.append((n, label, i, frag))

    # расплывчатые формулировки: specs целиком, «Критерии успеха» в proposal; в бизнес-анализе - «Проблема и цель»
    # и колонка «Критерии приёмки» таблицы историй
    for label, lines in lines_by_file.items():
        in_crit = in_purpose = in_goal = False
        crit_col = None  # колонка «Критерии приёмки» таблицы историй в intent/analysis.md
        for i, line in lines:
            if line.lstrip().startswith("#"):
                low = line.lstrip("# ").strip().lower()
                in_crit = "критерии успеха" in low
                in_goal = re.match(r"(?:\d+[.)]\s*)?проблема и цель", low) is not None
                in_purpose = low == "purpose"
                crit_col = None  # таблица историй кончается на следующем заголовке
            if label == "proposal.md":
                if not in_crit:
                    continue
            elif label == ANALYSIS:
                if not in_goal:
                    cells = [c.strip().lower() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
                    if cells and cells[0].startswith("id"):  # заголовок таблицы историй
                        crit_col = next((k for k, c in enumerate(cells) if c.startswith("критери")), None)
                    if crit_col is None or crit_col >= len(cells):
                        continue
                    line = cells[crit_col]
            elif not label.startswith("specs/") or in_purpose:
                continue
            for m in VAGUE.finditer(line):
                warns.append(f"{label}:{i}: расплывчатая формулировка «{m.group(1)}» - заменить измеримым критерием")

    # дубли
    groups = {}
    for n, label, i, frag in all_units:
        groups.setdefault(n, {})[(label, i)] = frag
    exact = {n: g for n, g in groups.items() if len(g) > 1}
    for n, g in sorted(exact.items(), key=lambda kv: -len(kv[0])):
        locs = "; ".join(f"{l}:{i}" for (l, i) in sorted(g))
        warns.append(f"дубль текста ({len(g)} места): {locs} - «{next(iter(g.values()))}»")
    uniq = [(n, next(iter(g))) for n, g in groups.items() if n not in exact]
    if len(uniq) > 1500:
        notes.append(f"почти-дубли не проверялись: слишком много предложений ({len(uniq)})")
    else:
        toks = [set(n.split()) for n, _ in uniq]
        near = []
        for x in range(len(uniq)):
            for y in range(x + 1, len(uniq)):
                a_, b_ = uniq[x][0], uniq[y][0]
                if min(len(a_), len(b_)) / max(len(a_), len(b_)) < 0.8:
                    continue
                inter = len(toks[x] & toks[y])
                if inter / len(toks[x] | toks[y]) < 0.6:
                    continue
                r = SequenceMatcher(None, a_, b_).ratio()
                if r >= 0.88:
                    near.append((r, uniq[x][1], uniq[y][1], groups[a_][uniq[x][1]]))
        near.sort(key=lambda t: -t[0])
        for r, p, q, frag in near[:a.max_near]:
            warns.append(f"почти-дубль ({r:.0%}): {p[0]}:{p[1]} и {q[0]}:{q[1]} - «{frag}»")
        if len(near) > a.max_near:
            notes.append(f"почти-дублей ещё {len(near) - a.max_near} (показаны первые {a.max_near})")

    # орфография
    if a.spell:
        allow = read_allow(a.allow or str(change.resolve().parent.parent / "spellcheck-allow.txt"))
        first = {}
        for label, lines in lines_by_file.items():
            for i, line in lines:
                clean = PLACEHOLDER.sub(" ", ID_TOKEN.sub(" ", line))
                for m in re.finditer(r"(?<![\w])([A-Za-zА-Яа-яЁё]{3,})(?![\w])", clean):
                    w = m.group(1)
                    if (LAT.search(w) and CYR.search(w)) or w.isupper() or re.search(r"[a-zа-яё][A-ZА-ЯЁ]", w) or w.lower() in allow:
                        continue
                    first.setdefault(w, (label, i))
        unknown, err = run_spell(set(first), a.dict)
        if err:
            notes.append(f"орфография не проверена: {err}")
        else:
            bad = sorted(w for w in first if w in unknown)
            for w in bad[:60]:
                warns.append(f"{first[w][0]}:{first[w][1]}: возможная опечатка «{w}» (термин проекта - добавь в spellcheck-allow.txt)")
            if len(bad) > 60:
                notes.append(f"неизвестных слов ещё {len(bad) - 60}")
    else:
        notes.append("орфография словарём не проверялась (флаг --spell); проверку выполняет агент по тексту")

    failed = bool(errs) or (a.strict and bool(warns))
    stats = {"files": len(files), "units": len(all_units)}
    if a.json:
        print(json.dumps({"ok": not failed, "errors": errs, "warnings": warns, "notes": notes, "stats": stats},
                         ensure_ascii=False, indent=2))
    else:
        for e in errs:
            print("ERROR  ", e)
        for w in warns:
            print("WARNING", w)
        for n in notes:
            print("INFO   ", n)
        print(f"\nФайлов: {stats['files']}, проверено фрагментов текста: {stats['units']}")
        print(f"Итог: {'ОШИБКИ' if failed else 'OK'} (ошибок: {len(errs)}, предупреждений: {len(warns)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
