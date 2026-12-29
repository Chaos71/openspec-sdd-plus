#!/usr/bin/env python3
"""Установка расширения sdd-plus в проект OpenSpec.

  python install.py [путь/к/проекту] [--dry-run] [--keep-default-schema] [--remove]

Что делает:
  1. Копирует openspec/schemas/sdd-plus и скрипты openspec/scripts (trace-check.py, text-check.py) в проект.
  2. Делает sdd-plus схемой по умолчанию в openspec/config.yaml (бэкап .bak), если не указан --keep-default-schema.
  3. Идемпотентно добавляет блок между маркерами sdd-plus:begin/end в сгенерированные OpenSpec skills и commands
     (new / propose / continue / ff / update / apply / verify / archive / bulk-archive / sync). Повторный запуск заменяет блок, а не дублирует его.
  4. В frontmatter skills с `allowed-tools: Bash(openspec:*)` дописывает разрешение на запуск только trace-check.py и text-check.py
     (иначе skill не сможет вызвать скрипты).
  5. Создаёт skill `openspec-review-change` и команду `/opsx:review` (проверка артефактов на полноту, согласованность,
     тестируемость, трассировку, дубли текста и орфографию) рядом с найденными skills и commands.
  6. Создаёт skill `openspec-baseline` и команду `/opsx:baseline`: спецификация существующего кода «как есть» для мастер-спеки.
  --remove убирает блоки, это разрешение и skills/команды review и baseline из skills/commands (схема и скрипты остаются).

После `openspec init` / `openspec update` skills и commands перегенерируются - запусти install.py снова.
Схема и config.yaml этим не затрагиваются, поэтому генерация артефактов продолжит работать и без патчей.
"""
import argparse
import fnmatch
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BEGIN, END = "<!-- sdd-plus:begin -->", "<!-- sdd-plus:end -->"
SCHEMA = "sdd-plus"
PATTERNS = ["*/skills/openspec-*/SKILL.md", "*/commands/opsx/*.md", "*/commands/opsx-*.md",
            "*/prompts/opsx-*.md", "*/workflows/opsx-*.md"]
SKIP_DIRS = {"node_modules", ".git", "openspec"}


def kind_of(path):
    name = path.parent.name if path.name.lower() == "skill.md" else path.stem
    tokens = set(re.split(r"[-_.:]", name.lower()))
    if "apply" in tokens:
        return "apply"
    if "verify" in tokens:
        return "verify"
    if "bulk" in tokens:
        return "bulk"
    if "archive" in tokens:
        return "archive"
    if "sync" in tokens:
        return "sync"
    if "update" in tokens:
        return "update"
    if "new" in tokens:
        return "new"
    if "continue" in tokens:
        return "continue"
    if tokens & {"ff", "propose"}:
        return "create"
    return None


def strip_block(text):
    pat = re.compile(r"\n*" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n*", re.S)
    return pat.sub("\n", text).rstrip("\n") + "\n"


TOOLS = ["Bash(python openspec/scripts/trace-check.py:*)", "Bash(python3 openspec/scripts/trace-check.py:*)"]
TOOLS_SUFFIX = ", " + ", ".join(TOOLS)


def set_tools(text, add):
    """Оригинальные skills ограничены `allowed-tools: Bash(openspec:*)`: добавляем разрешение на запуск trace-check
    (только этот скрипт). Строки в формате YAML-списка, в кавычках или в [] не трогаем."""
    text = text.replace(TOOLS_SUFFIX, "")
    if not add or not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end < 0:
        return text
    fm, rest = text[:end], text[end:]

    def sub(m):
        v = m.group(2).strip()
        return m.group(0) if not v or v[0] in "[-'\"" else m.group(1) + m.group(2).rstrip() + TOOLS_SUFFIX
    return re.sub(r"^(allowed-tools:[ \t]*)(.*)$", sub, fm, count=1, flags=re.M) + rest


def discover(root):
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(".md"):
                p = Path(cur) / f
                if any(fnmatch.fnmatch(p.as_posix(), pat) for pat in PATTERNS):
                    yield p


MARK = "<!-- sdd-plus:managed -->"
TEXT_TOOLS = ["Bash(python openspec/scripts/text-check.py:*)", "Bash(python3 openspec/scripts/text-check.py:*)"]
# Создаваемые skills и команды: (имя skill, суффикс команды, заголовок, description skill, description команды, теги, файл с текстом)
EXTRAS = [
    ("openspec-review-change", "review", "OpenSpec: Review",
     "Review the planning artifacts of an OpenSpec change for completeness, consistency, testability, "
     "traceability, duplicate text and spelling before implementation. Use when the user wants a quality check of a change. "
     "Also use when the user says \"openspec review\" or \"opsx review\".",
     "Review change artifacts for completeness, consistency, testability, traceability, duplicate text and spelling",
     "workflow, artifacts, review", "review-body.md"),
    ("openspec-baseline", "baseline", "OpenSpec: Baseline",
     "Reverse-engineer a specification from existing code: create an sdd-plus change that describes current behavior as-is "
     "and prepare it for syncing into the main specs. Use when the user needs a main spec for code that already exists, "
     "without implementing anything. Also use when the user says \"openspec baseline\" or \"opsx baseline\".",
     "Create a baseline change that documents existing code as requirements, data model and contracts",
     "workflow, specs, baseline", "baseline-body.md"),
]


def skill_fm(name, desc):
    return ("---\n"
            f"name: {name}\n"
            f"description: {desc}\n"
            "allowed-tools: Bash(openspec:*), " + ", ".join(TOOLS + TEXT_TOOLS) + "\n"
            "compatibility: Requires openspec CLI and Python 3.\n"
            "metadata:\n"
            "  author: sdd-plus\n"
            "  version: \"1.0\"\n"
            "---\n\n")


def cmd_fm(title, desc, tags):
    return ("---\n"
            f"name: \"{title}\"\n"
            f"description: {desc}\n"
            "category: Workflow\n"
            f"tags: [{tags}]\n"
            "---\n\n")


def extra_targets(root):
    """Где создать skills и команды review и baseline: рядом с найденными skills и commands OpenSpec."""
    out = {}
    for skill, suffix, title, sdesc, cdesc, tags, fname in EXTRAS:
        body = (HERE / "extras" / fname).read_text(encoding="utf-8").strip() + "\n"
        for p in discover(root):
            if p.name.lower() == "skill.md":
                out[p.parent.parent / skill / "SKILL.md"] = skill_fm(skill, sdesc) + MARK + "\n\n" + body
            elif p.parent.name == "opsx":
                out[p.parent / f"{suffix}.md"] = cmd_fm(title, cdesc, tags) + MARK + "\n\n" + body
            elif p.stem.startswith("opsx-"):
                out[p.parent / f"opsx-{suffix}.md"] = cmd_fm(title, cdesc, tags) + MARK + "\n\n" + body
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", nargs="?", default=".")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep-default-schema", action="store_true")
    ap.add_argument("--remove", action="store_true")
    a = ap.parse_args()
    target = Path(a.target).resolve()
    say = lambda m: print(("[dry-run] " if a.dry_run else "") + m)

    if not a.remove:
        if not (target / "openspec").is_dir():
            print(f"В {target} нет каталога openspec/. Сначала выполни `openspec init`.", file=sys.stderr)
            return 1
        say(f"схема -> {target / 'openspec' / 'schemas' / SCHEMA}")
        say(f"скрипты -> {target / 'openspec' / 'scripts'} (trace-check.py, text-check.py)")
        if not a.dry_run:
            shutil.copytree(HERE / "openspec" / "schemas" / SCHEMA,
                            target / "openspec" / "schemas" / SCHEMA, dirs_exist_ok=True)
            (target / "openspec" / "scripts").mkdir(parents=True, exist_ok=True)
            for sc in sorted((HERE / "openspec" / "scripts").glob("*.py")):
                shutil.copy2(sc, target / "openspec" / "scripts" / sc.name)
        cfg = target / "openspec" / "config.yaml"
        if a.keep_default_schema:
            say("схема по умолчанию не меняется; используй: openspec new change <имя> --schema " + SCHEMA)
        elif not cfg.exists():
            say("config.yaml создаётся из config.yaml.example")
            if not a.dry_run:
                shutil.copy2(HERE / "openspec" / "config.yaml.example", cfg)
        else:
            text = cfg.read_text(encoding="utf-8")
            new = (re.sub(r"^schema:.*$", f"schema: {SCHEMA}", text, count=1, flags=re.M)
                   if re.search(r"^schema:", text, re.M) else f"schema: {SCHEMA}\n" + text)
            if new != text:
                say(f"config.yaml: schema -> {SCHEMA} (бэкап config.yaml.bak)")
                if not a.dry_run:
                    shutil.copy2(cfg, cfg.with_suffix(".yaml.bak"))
                    cfg.write_text(new, encoding="utf-8")
            say("rules/context в config.yaml не трогаю: возьми нужное из config.yaml.example")

    patched = skipped = 0
    for p in sorted(discover(target)):
        k = kind_of(p)
        if k is None:
            continue
        text = p.read_text(encoding="utf-8")
        new = set_tools(strip_block(text), not a.remove)
        if not a.remove:
            add = (HERE / "patches" / f"{k}.md").read_text(encoding="utf-8").strip()
            new = new.rstrip("\n") + "\n\n" + BEGIN + "\n" + add + "\n" + END + "\n"
        if new == text:
            skipped += 1
            continue
        say(f"{'очищен' if a.remove else 'патч ' + k}: {p.relative_to(target)}")
        if not a.dry_run:
            p.write_text(new, encoding="utf-8")
        patched += 1
    print(f"Файлов skills/commands изменено: {patched}, без изменений: {skipped}")
    made = 0
    if a.remove:
        for p in sorted(discover(target)):
            if MARK in p.read_text(encoding="utf-8"):
                say(f"удалён: {p.relative_to(target)}")
                if not a.dry_run:
                    p.unlink()
                    if p.name == "SKILL.md" and not any(p.parent.iterdir()):
                        p.parent.rmdir()
                made += 1
    else:
        for path, content in sorted(extra_targets(target).items()):
            if path.exists() and path.read_text(encoding="utf-8") == content:
                continue
            say(f"extra: {path.relative_to(target)}")
            if not a.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            made += 1
    print(f"Skills и команды review и baseline: {'удалено' if a.remove else 'создано или обновлено'} файлов: {made}")
    if patched == 0 and not a.remove:
        print("Skills/commands OpenSpec не найдены (или уже пропатчены). Если их нет - выполни `openspec init`, "
              "затем запусти install.py снова.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
