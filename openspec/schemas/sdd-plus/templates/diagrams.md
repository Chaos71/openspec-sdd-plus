- **Эпик:** <EPIC>
- **Фича:** <FEATURE>
- **Задача аналитика:** <ANALYST-TASK>

# Диаграммы

<!-- Нет диаграмм -> заголовок + «Не применимо: <причина>».
     Каждая диаграмма - отдельный блок; номер фичи в ID блока - в нижнем регистре, как в ID требований.
     Номера DIA общие для data-model.md и diagrams.md: ER-диаграмма в data-model.md занимает DIA-<feature>-001,
     поэтому здесь нумерация начинается с DIA-<feature>-002. Если ER-диаграммы нет, начинай с DIA-<feature>-001.
     Поле-ссылку на REQ и DEC не добавляй: единственный источник связей - traceability.md. -->

### DIA-<feature>-002 Контекст и компоненты

- **Вид:** component (flowchart)
- **Назначение:** границы изменения, участники и связи
- **Статус:** new | changed | removed

```mermaid
flowchart LR
  subgraph A["Сервис A"]
    A1[Компонент]
  end
  subgraph B["Сервис B"]
    B1[Компонент]
  end
  A1 -->|протокол / топик| B1
```

### DIA-<feature>-003 <Процесс> (as-is)

- **Вид:** sequence
- **Назначение:** текущее взаимодействие
- **Статус:** new | changed | removed

```mermaid
sequenceDiagram
  participant C as Клиент
  participant A as Сервис A
  participant B as Сервис B
  C->>A: запрос
  A->>B: синхронный вызов
  alt успех
    B-->>A: 200 OK
  else ошибка / таймаут
    B--xA: ошибка
  end
  A-->>C: ответ
```

### DIA-<feature>-004 <Процесс> (to-be)

- **Вид:** sequence
- **Назначение:** целевое взаимодействие, включая ошибки и ретраи
- **Статус:** new | changed | removed

```mermaid
sequenceDiagram
  participant A as Сервис A
  participant K as Брокер
  participant B as Сервис B
  A->>K: событие
  K-->>B: доставка (at-least-once)
  loop до N попыток
    B->>B: обработка
  end
  opt исчерпаны ретраи
    B->>K: в DLQ
  end
```

### DIA-<feature>-005 Жизненный цикл <сущности / диалога>

- **Вид:** state
- **Назначение:** состояния и допустимые переходы
- **Статус:** new | changed | removed

```mermaid
stateDiagram-v2
  [*] --> NEW
  NEW --> PROCESSING: событие получено
  PROCESSING --> DONE: успех
  PROCESSING --> FAILED: ошибка
  FAILED --> PROCESSING: повтор
  DONE --> [*]
```

<!--
Другие виды (создавай только если они нужны профилю):
- activity: flowchart TD с ромбами {условие}
- class: classDiagram (классы, интерфейсы, связи)
- deployment: flowchart с subgraph для узлов/окружений
Mermaid не имеет отдельных use-case/component/deployment нотаций - используй flowchart.
Если проект требует PlantUML - замени блоки на ```plantuml (правило в config.yaml: rules.diagrams).
-->
