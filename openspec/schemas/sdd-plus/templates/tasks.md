- **Эпик:** <EPIC>
- **Фича:** <FEATURE>
- **Задача аналитика:** <ANALYST-TASK>

## 1. <Группа: схема данных / контракты / ...>

- [ ] 1.1 <действие> [REQ-<capability>-<feature>-001, DM-001]
- [ ] 1.2 Тест: <что проверяем> [REQ-<capability>-<feature>-001.S1, REQ-<capability>-<feature>-001.S2]

## 2. <Группа: реализация>

- [ ] 2.1 <действие> [REQ-<capability>-<feature>-001, CON-EVT-001]

## 3. <Группа: rollout / переключение>

- [ ] 3.1 <этап из design> [REQ-<capability>-<feature>-001, DEC-001]

## 4. Верификация и трассировка

- [ ] 4.1 Прогнать тесты и обновить статусы в traceability.md [REQ-<capability>-<feature>-001]
- [ ] 4.2 Запустить `python openspec/scripts/trace-check.py openspec/changes/<change>` без ошибок [DEC-001]
