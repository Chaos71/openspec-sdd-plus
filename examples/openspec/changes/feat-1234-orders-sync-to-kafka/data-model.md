- **Эпик:** EPIC-100
- **Фича:** FEAT-1234
- **Задача аналитика:** AN-5678

# Модель данных

## ER-диаграмма

### DIA-feat-1234-001 ER-диаграмма заказ, outbox и обработанные события

- **Назначение:** связи сущностей ORDER, OUTBOX_EVENT и PROCESSED_EVENT в orders-service и billing-service
- **Статус:** new

```mermaid
erDiagram
  ORDER ||--o{ OUTBOX_EVENT : "порождает"
  ORDER {
    uuid id PK
    string status
    timestamp created_at
  }
  OUTBOX_EVENT {
    uuid id PK
    uuid aggregate_id FK
    string event_type
    jsonb payload
    timestamp created_at
    timestamp published_at "NULL пока не отправлено"
  }
  PROCESSED_EVENT {
    uuid event_id PK
    uuid invoice_id
    timestamp processed_at
  }
```

## Сущности

### DM-feat-1234-001 OutboxEvent

- **Статус:** new
- **Хранилище:** БД orders-service

| Поле | Тип | Nullable | Ограничения / значения | PII | Источник |
|---|---|---|---|---|---|
| id | uuid | нет | PK, он же eventId | нет | генерируется |
| aggregate_id | uuid | нет | FK -> order.id | нет | заказ |
| event_type | text | нет | `OrderCreated` | нет | код |
| payload | jsonb | нет | валидно по схеме CON-EVT-feat-1234-001 | нет | заказ |
| created_at | timestamptz | нет | default now() | нет | БД |
| published_at | timestamptz | да | NULL до подтверждения брокером | нет | relay |

**Ключи и индексы:** PK(id); частичный индекс по created_at WHERE published_at IS NULL.

**Инварианты:** запись создаётся в той же транзакции, что и заказ; published_at != NULL означает подтверждённую доставку в брокер.

**Retention и объём:** опубликованные записи удаляются через 7 суток.

### DM-feat-1234-002 ProcessedEvent

- **Статус:** new
- **Хранилище:** БД billing-service

| Поле | Тип | Nullable | Ограничения / значения | PII | Источник |
|---|---|---|---|---|---|
| event_id | uuid | нет | PK | нет | заголовок eventId |
| invoice_id | uuid | нет | FK -> invoice.id | нет | billing |
| processed_at | timestamptz | нет | default now() | нет | БД |

**Ключи и индексы:** PK(event_id).

**Инварианты:** на один event_id существует не более одного счёта.

**Retention и объём:** 30 суток (больше максимального срока хранения топика).

## Миграции

| Шаг | Действие | Обратимо | Примечание |
|---|---|---|---|
| 1 | Создать outbox_event в orders-service | да | пустая таблица, без блокировок |
| 2 | Создать processed_event в billing-service | да | пустая таблица |

```sql
CREATE TABLE outbox_event (
  id uuid PRIMARY KEY,
  aggregate_id uuid NOT NULL REFERENCES orders(id),
  event_type text NOT NULL,
  payload jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz
);
CREATE INDEX outbox_unpublished ON outbox_event (created_at) WHERE published_at IS NULL;
```
