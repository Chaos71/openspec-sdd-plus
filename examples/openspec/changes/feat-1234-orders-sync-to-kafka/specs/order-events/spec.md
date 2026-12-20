- **Эпик:** EPIC-100
- **Фича:** FEAT-1234
- **Задача аналитика:** AN-5678

## Purpose

Надёжная асинхронная передача факта создания заказа из orders-service в billing-service через Kafka.

## ADDED Requirements

### Requirement: Публикация OrderCreated
orders-service SHALL атомарно с сохранением заказа записать событие OrderCreated для публикации в Kafka.

- **ID:** REQ-order-events-feat-1234-001
- **Тип:** FR
- **Приоритет:** MUST
- **Верификация:** test

#### Scenario: REQ-order-events-feat-1234-001.S1 Заказ создан при доступном Kafka
- **WHEN** клиент создаёт заказ
- **THEN** заказ сохранён и событие OrderCreated доставлено в топик

#### Scenario: REQ-order-events-feat-1234-001.S2 Kafka недоступна
- **WHEN** клиент создаёт заказ, а Kafka недоступна
- **THEN** заказ создан успешно, событие остаётся неотправленным и публикуется после восстановления

### Requirement: Идемпотентное потребление
billing-service SHALL выставлять не более одного счёта на заказ независимо от числа доставок события.

- **ID:** REQ-order-events-feat-1234-002
- **Тип:** FR
- **Приоритет:** MUST
- **Верификация:** test

#### Scenario: REQ-order-events-feat-1234-002.S1 Первая доставка
- **WHEN** billing получает OrderCreated с новым eventId
- **THEN** создан ровно один счёт

#### Scenario: REQ-order-events-feat-1234-002.S2 Повторная доставка
- **WHEN** billing получает OrderCreated с уже обработанным eventId
- **THEN** второй счёт не создан, офсет зафиксирован

#### Scenario: REQ-order-events-feat-1234-002.S3 Неустранимая ошибка
- **WHEN** обработка события завершается ошибкой 3 раза подряд
- **THEN** событие помещено в DLQ и обработка следующих событий продолжается

### Requirement: Задержка доставки
Система SHALL создавать счёт не позднее 5 секунд (p99) после создания заказа при нагрузке 200 событий в секунду.

- **ID:** REQ-order-events-feat-1234-003
- **Тип:** NFR
- **Приоритет:** SHOULD
- **Верификация:** metric

#### Scenario: REQ-order-events-feat-1234-003.S1 Нагрузочный тест
- **WHEN** в течение 10 минут создаётся 200 заказов в секунду
- **THEN** p99 задержки «заказ создан -> счёт создан» не превышает 5 с
