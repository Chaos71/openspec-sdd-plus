- **Эпик:** EPIC-100
- **Фича:** FEAT-1234
- **Задача аналитика:** AN-5678

## 1. Схема данных

- [ ] 1.1 Миграция: таблица outbox_event в orders-service [REQ-order-events-feat-1234-001, DM-001]
- [ ] 1.2 Миграция: таблица processed_event в billing-service [REQ-order-events-feat-1234-002, DM-002]

## 2. Контракты и инфраструктура

- [ ] 2.1 Создать топики и ACL, зарегистрировать схему [REQ-order-events-feat-1234-001, CON-EVT-001, CON-EVT-002]
- [ ] 2.2 Метрики и алерты: lag, возраст outbox, DLQ [REQ-order-events-feat-1234-003, DEC-004]

## 3. Реализация

- [ ] 3.1 Запись в outbox в транзакции создания заказа [REQ-order-events-feat-1234-001, DM-001, DEC-001]
- [ ] 3.2 Outbox relay с идемпотентным продюсером и ключом orderId [REQ-order-events-feat-1234-001, CON-EVT-001, DEC-002]
- [ ] 3.3 Консьюмер billing с таблицей дедупликации, ретраями и DLQ [REQ-order-events-feat-1234-002, CON-EVT-002, DM-002, DEC-003]
- [ ] 3.4 Тесты: публикация и недоступность Kafka [REQ-order-events-feat-1234-001.S1, REQ-order-events-feat-1234-001.S2, EX-001]
- [ ] 3.5 Тесты: идемпотентность и DLQ [REQ-order-events-feat-1234-002.S1, REQ-order-events-feat-1234-002.S2, REQ-order-events-feat-1234-002.S3, EX-002, EX-003]

## 4. Rollout

- [ ] 4.1 Этап 1: shadow-режим и сверка счетов [REQ-order-events-feat-1234-002, DEC-004]
- [ ] 4.2 Нагрузочный тест 200 событий/с [REQ-order-events-feat-1234-003.S1]
- [ ] 4.3 Этапы 2-3: переключение и удаление sync-вызова [REQ-order-events-feat-1234-001, DEC-004]

## 5. Верификация и трассировка

- [ ] 5.1 Прогнать тесты и обновить статусы в traceability.md [REQ-order-events-feat-1234-001]
- [ ] 5.2 Запустить trace-check без ошибок [DEC-004]
