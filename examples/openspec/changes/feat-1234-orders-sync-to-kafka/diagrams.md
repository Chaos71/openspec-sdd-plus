- **Эпик:** EPIC-100
- **Фича:** FEAT-1234
- **Задача аналитика:** AN-5678

# Диаграммы

### DIA-feat-1234-002 Контекст и компоненты

- **Вид:** component (flowchart)
- **Назначение:** границы изменения
- **Статус:** new

```mermaid
flowchart LR
  subgraph O["orders-service"]
    API[Order API] --> DB[(orders DB)]
    DB --> RELAY[Outbox relay]
  end
  RELAY -->|orders.order-created.v1| K{{Kafka}}
  K --> CONS
  subgraph B["billing-service"]
    CONS[Consumer] --> BDB[(billing DB)]
  end
  CONS -->|после 3 ошибок| DLQ{{orders.order-created.v1.dlq}}
```

### DIA-feat-1234-003 Создание заказа (as-is)

- **Вид:** sequence
- **Назначение:** текущее синхронное взаимодействие
- **Статус:** new

```mermaid
sequenceDiagram
  participant C as Клиент
  participant O as orders-service
  participant B as billing-service
  C->>O: POST /orders
  O->>B: POST /billing/invoices (таймаут 3 с)
  alt billing доступен
    B-->>O: 201 Created
    O-->>C: 201 Created
  else таймаут или ошибка
    B--xO: ошибка
    O-->>C: 502, заказ откатан
  end
```

### DIA-feat-1234-004 Создание заказа и счёт (to-be)

- **Вид:** sequence
- **Назначение:** целевой асинхронный поток с ошибками и ретраями
- **Статус:** new

```mermaid
sequenceDiagram
  participant C as Клиент
  participant O as orders-service
  participant R as Outbox relay
  participant K as Kafka
  participant B as billing-service
  C->>O: POST /orders
  O->>O: транзакция: заказ + outbox
  O-->>C: 201 Created
  R->>K: публикация OrderCreated
  K-->>B: доставка
  loop до 3 попыток
    B->>B: транзакция: processed_event + счёт
  end
  opt все попытки неудачны
    B->>K: в DLQ
  end
```

### DIA-feat-1234-005 Жизненный цикл записи outbox

- **Вид:** state
- **Назначение:** состояния записи outbox
- **Статус:** new

```mermaid
stateDiagram-v2
  [*] --> PENDING: заказ создан
  PENDING --> PUBLISHED: подтверждено брокером
  PENDING --> PENDING: ошибка публикации, повтор
  PUBLISHED --> [*]: удаление через 7 суток
```
