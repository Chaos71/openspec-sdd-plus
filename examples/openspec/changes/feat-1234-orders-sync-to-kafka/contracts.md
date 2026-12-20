- **Эпик:** EPIC-100
- **Фича:** FEAT-1234
- **Задача аналитика:** AN-5678

# Контракты и примеры

## B. События и сообщения

### CON-EVT-001 orders.order-created.v1

- **Реализует:** REQ-order-events-feat-1234-001, REQ-order-events-feat-1234-003, DEC-001, DEC-002, DM-001
- **Статус:** new
- **Продюсер:** orders-service **Консьюмеры:** billing-service
- **Семантика доставки:** at-least-once + идемпотентный консьюмер

| Параметр | Значение |
|---|---|
| Топик | `orders.order-created.v1` |
| Ключ партиционирования | `orderId` (порядок событий одного заказа) |
| Партиции / replication.factor | 12 / 3 |
| retention.ms / cleanup.policy | 604800000 (7 суток) / delete |
| Формат и реестр схем | JSON Schema, subject `orders.order-created.v1-value`, BACKWARD |
| Заголовки | `eventId`, `eventType`, `occurredAt`, `traceId`, `schemaVersion` |
| Идемпотентность / дедупликация | на стороне консьюмера по `eventId` (DM-002) |
| Ретраи и DLQ | 3 попытки с backoff 1/5/25 с, затем `orders.order-created.v1.dlq` (CON-EVT-002) |
| Порядок и дубликаты | порядок в рамках orderId; дубликаты возможны |
| Продюсер: acks / enable.idempotence | all / true |
| Консьюмер: group.id / commit / обработка ошибок | `billing-invoicing` / после коммита транзакции БД / ретраи, затем DLQ |
| ACL | orders-service: write; billing-service: read |

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["eventId", "orderId", "customerId", "totalAmount", "currency", "occurredAt"],
  "properties": {
    "eventId": { "type": "string", "format": "uuid" },
    "orderId": { "type": "string", "format": "uuid" },
    "customerId": { "type": "string" },
    "totalAmount": { "type": "string", "pattern": "^[0-9]+\\.[0-9]{2}$" },
    "currency": { "type": "string", "enum": ["RUB", "EUR", "USD"] },
    "occurredAt": { "type": "string", "format": "date-time" }
  }
}
```

### CON-EVT-002 orders.order-created.v1.dlq

- **Реализует:** REQ-order-events-feat-1234-002, DEC-003
- **Статус:** new
- **Продюсер:** billing-service **Консьюмеры:** разбор вручную командой Billing
- **Семантика доставки:** at-least-once

| Параметр | Значение |
|---|---|
| Топик | `orders.order-created.v1.dlq` |
| Ключ партиционирования | `orderId` |
| Партиции / replication.factor | 3 / 3 |
| retention.ms / cleanup.policy | 2592000000 (30 суток) / delete |
| Заголовки | исходные + `dlqReason`, `dlqAttempts` |

## E. Примеры

### EX-001 Успешная публикация

- **Иллюстрирует:** REQ-order-events-feat-1234-001.S1
- **Контракт:** CON-EVT-001

**Вход:**
```json
{
  "eventId": "3f1c9a52-8d41-4b7e-9a0c-1e5f6b7a2c10",
  "orderId": "b2d7c0de-52a1-4e0b-8f3a-77c1a9e4d001",
  "customerId": "C-10442",
  "totalAmount": "1499.00",
  "currency": "RUB",
  "occurredAt": "2026-11-09T11:24:05Z"
}
```

**Ожидаемый результат:** сообщение в `orders.order-created.v1` с ключом `b2d7c0de-52a1-4e0b-8f3a-77c1a9e4d001`, в БД billing создан один счёт.

### EX-002 Повторная доставка

- **Иллюстрирует:** REQ-order-events-feat-1234-002.S2
- **Контракт:** CON-EVT-001

**Вход:** то же сообщение с `eventId = 3f1c9a52-8d41-4b7e-9a0c-1e5f6b7a2c10` приходит второй раз.

**Ожидаемый результат:** вставка в processed_event нарушает PK, транзакция откатывается, счёт не создаётся, офсет фиксируется.

### EX-003 Невалидное сообщение

- **Иллюстрирует:** REQ-order-events-feat-1234-002.S3
- **Контракт:** CON-EVT-002

**Вход:** сообщение с `"currency": "XXX"`.

**Ожидаемый результат:** 3 неудачные попытки, затем сообщение в DLQ с заголовком `dlqReason=SCHEMA_VALIDATION`.

## F. Совместимость и версионирование

Эндпоинт `POST /billing/invoices` помечается deprecated на этапе 2 и удаляется на этапе 3 (см. DEC-004). Эволюция схемы события - только BACKWARD-совместимая, ломающие изменения - в топик `v2`.
