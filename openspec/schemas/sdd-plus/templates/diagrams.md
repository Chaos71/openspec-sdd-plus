- **Эпик:** <EPIC>
- **Фича:** <FEATURE>
- **Задача аналитика:** <ANALYST-TASK>

# Диаграммы

<!-- Нет диаграмм -> заголовок + «Не применимо: <причина>». Каждая диаграмма имеет ID и список покрываемых REQ. -->

### DIA-001 Контекст и компоненты

- **Вид:** component (flowchart)
- **Назначение:** границы изменения, участники и связи
- **Покрывает:** REQ-<capability>-<feature>-001, DEC-001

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

### DIA-002 <Процесс> (as-is)

- **Вид:** sequence
- **Назначение:** текущее взаимодействие
- **Покрывает:** REQ-<capability>-<feature>-001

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

### DIA-003 <Процесс> (to-be)

- **Вид:** sequence
- **Назначение:** целевое взаимодействие, включая ошибки и ретраи
- **Покрывает:** REQ-<capability>-<feature>-001, DEC-001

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

### DIA-004 Жизненный цикл <сущности / диалога>

- **Вид:** state
- **Назначение:** состояния и допустимые переходы
- **Покрывает:** REQ-<capability>-<feature>-001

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
