- **Эпик:** <EPIC>
- **Фича:** <FEATURE>
- **Задача аналитика:** <ANALYST-TASK>

<!-- Режим baseline (в proposal.md стоит **Режим:** baseline): только ## ADDED Requirements;
     после строки **Верификация:** добавь **Источник:** путь:строка[, путь:строка] - где в коде реализовано поведение
     (trace-check в этом режиме требует её, MODIFIED/REMOVED запрещены). -->

## Purpose

<!-- ТОЛЬКО для новой capability: 1-3 предложения, зачем она существует (sync копирует это в main spec дословно).
     Для изменяемой существующей capability удали всю секцию Purpose. -->
Кратко: что делает capability и зачем она существует (1-3 предложения).

## ADDED Requirements

### Requirement: <имя требования>
Система SHALL <одно наблюдаемое поведение>.

- **ID:** REQ-<capability>-<feature>-001
- **Тип:** FR
- **Приоритет:** MUST
- **Верификация:** test

#### Scenario: REQ-<capability>-<feature>-001.S1 <успешный путь>
- **WHEN** <условие или действие>
- **THEN** <наблюдаемый результат>

#### Scenario: REQ-<capability>-<feature>-001.S2 <ошибка или граничный случай>
- **WHEN** <условие>
- **THEN** <наблюдаемый результат>

<!--
Другие секции (добавляй только нужные, удали остальное):

## MODIFIED Requirements
### Requirement: <ТОЧНО такое же имя, как в openspec/specs/>
(скопируй требование целиком: SHALL-предложение, строку **ID:** без изменений, все сценарии - и измени;
добавь строку - **База:** <хеш> из: python3 openspec/scripts/trace-check.py --base-hash <capability> "<имя>")

## REMOVED Requirements
### Requirement: <имя>
- **ID:** REQ-<capability>-<feature>-NNN
- **База:** <хеш>
**Reason**: <почему удаляем>
**Migration**: <что делать вместо>

## RENAMED Requirements
- FROM: `### Requirement: <старое имя>`
- TO: `### Requirement: <новое имя>`

Для NFR: Тип: NFR, в THEN - число, единица и условия замера (нагрузка, перцентиль, окружение).
-->
