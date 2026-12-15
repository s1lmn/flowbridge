# Карта P0

Статус относится к приложению и локальным проверкам, не к доставке во внешнее производство. [Измерения](docs/TEST_REPORT.md) · [границы](LIMITATIONS.md).

| ID | Реализация | Проверка и наблюдение |
|---|---|---|
| FB-01 | [Реестр](api/db.py), [пробы](api/connectors.py), [карточки](web/app/admin.tsx) | `test_connections_allowlist_and_n8n_fallback`: REST, webhook, CSV, read-only PostgreSQL, n8n; отзыв блокирует новую операцию, без ключей есть fallback |
| FB-02 | [Язык шагов](api/workflow.py), [мастер](web/app/workflows.tsx) | `test_wizard_publish_cancel_and_reporting`, `test_backoff_limit_and_version_pinning`; создание, dry-run, конфликт версий; старый запуск не сменил лимит попыток |
| FB-03 | [HMAC и планировщик](api/engine.py), [часовой пояс](api/auth.py) | `test_ingress_signature_dedup_and_redaction`, `test_schedule_filter_delay_and_condition`; старый timestamp отвергнут, повторный тик не создал событие, смена зоны проверена в UI |
| FB-04 | [Преобразования и preview](api/workflow.py) | `test_defaults_preview_and_no_side_effect`, `test_invalid_and_expiry`; обязательность, тип, default и константа. Неверные данные остановлены до вызова склада |
| FB-05 | [Миграция](api/migrations/001_core.sql), [accept и advance](api/engine.py) | `test_atomic_rollback`, `test_one_hundred_parallel_repeats`; после имитации отката обе таблицы пусты |
| FB-06 | [Политика ответа и backoff](api/engine.py), [симулятор](api/simulator.py) | `test_transient_warehouse_and_timeout`, `test_backoff_limit_and_version_pinning`; 429, 500, таймаут, 503 до лимита, 422 без циклических повторов |
| FB-07 | [API](api/main.py), [история](web/app/executions.tsx) | `test_ingress_signature_dedup_and_redaction` и [скриншот](docs/screens/02-attempts.png); видны correlation, версия, время, шаг и код, без сырых полей |
| FB-08 | [Сверка](api/engine.py), [повтор](web/app/executions.tsx) | `test_replay_resumes_failed_step_only`, `test_legacy_key_reconciliation_and_ambiguity`; подтверждённый шаг не отправлен дважды, неоднозначный заблокирован |
| FB-09 | [Готовые JSON](n8n), [CLI](scripts/check-n8n.sh), [Public API](api/connectors.py) | `test_safe_n8n_projection` и [проверка на локальном n8n](docs/n8n-check.txt) |
| FB-10 | [Агрегация](api/reporting.py), [график](web/app/overview.tsx), [CSV](api/main.py) | `test_invalid_and_expiry`, `test_wizard_publish_cancel_and_reporting`; три сбоя дают событие оповещения, фильтрация по периоду и скачивание CSV проверены через браузер |

## Приёмочные испытания

| ID | Статус | Доказательство |
|---|---|---|
| FB-A1 | Пройдено | 100 повторов и единственная CRM-запись: [прогон 1](docs/load.json), [прогон 2](docs/load-repeat.json); отдельный запуск команды `scripts.order` |
| FB-A2 | Пройдено | HTTP 500 → повтор только склада, постоянная 503 → DLQ, 422 → ручной replay CRM. [Движок](tests/test_engine.py), [браузер](docs/browser-check.txt) |
| FB-A3 | Пройдено | Дочерний процесс реально завершился с кодом 69 между ответом получателя и фиксацией. Истечение lease ускорено SQL в тесте. Затем сверка, одна запись и уведомление. Есть отдельный обрыв самого соединения |
| FB-A4 | Пройдено | p95 40,09 и 52,10 мс при пороге ≤500 мс. Все 1 000 валидных дошли в каждом прогоне; 20 дефектных остановлены на mapping |
| FB-A5 | Пройдено в проверенном контуре | [Роли и контрольные значения](tests/test_api.py): запрет публикации, повтора и экспорта для viewer, проверка ответов, CSV и перехваченных логов; дополнительно в UI |
| FB-A6 | Пройдено | [n8n 2.49.9](docs/n8n-check.txt): импорт, CLI-исполнение, публичный API и переход в редактор. Отдельный Docker-профиль описан, его контейнер здесь не запускался |

Тесты: [API](tests/test_api.py), [движок](tests/test_engine.py), [пользовательский путь](scripts/e2e.py), [нагрузка](scripts/load.py).

## Дополнительная проверка FB-08

`pending` в локальном HTTP-симуляторе → `confirmed_write` и `reconcile` в [движке](api/engine.py) → [проверки целостности и финальности ответов](tests/test_engine.py), [шаг CRM ответила 202](scripts/e2e.py). [Открытая модель](public-demo/) показывает решение на синтетических данных, отдельно от лаборатории.
