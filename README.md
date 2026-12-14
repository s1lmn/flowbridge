# FlowBridge

**Как восстановить доставку заказа, не отправляя его в CRM дважды?** Локальный стенд показывает, что делать после временного сбоя, явного отказа и потери ответа уже после записи.

[Страница кейса](portfolio/index.html) · [Видео · 76 секунд, MP4](docs/flowbridge.mp4) · [Демонстрация](DEMO.md) · [Результаты испытаний](docs/TEST_REPORT.md) · [Архитектура](ARCHITECTURE.md) · [OpenAPI](docs/openapi.json)

![Мониторинг Northline: динамика доставки, число записей и последние сбои](docs/screens/01-overview.png)

Вымышленный магазин Northline получает заказ через подписанный webhook. Склад проверяет остатки, CRM сохраняет заказ, канал уведомлений подтверждает доставку. Внешние получатели заменены собственным HTTP-сервисом с отдельными транзакциями. **Не клиентское внедрение.**

## Запустить

С Docker Compose v2 из корня репозитория:

```sh
docker compose up --build
```

Откройте **[127.0.0.1:3181](http://127.0.0.1:3181)** после миграций и наполнения базы. Ключи создаются локально, оплачиваемые API не нужны. Выберите «Инженер» и нажмите «Открыть демо». Нужны свободный порт 3181 и доступ к реестрам при первой сборке.

**Проверенный вариант без Docker** на Linux x86-64, Python 3.12 + venv, Node.js 24 и npm, не от root:

```sh
./scripts/lab.sh demo
```

Этот вариант ставит зависимости внутрь проекта, поднимает отдельные PostgreSQL, Redis, API, HTTP-симулятор, диспетчер, Celery и production-сборку Next.js. Остановка: Ctrl+C. [Порты, безопасный сброс и n8n](RUNBOOK.md).

## Три проверки за пару минут

1. **Тестовый заказ → Склад недоступен.** В истории: 500, повтор склада, одна успешная запись CRM.
2. **Тестовый заказ → Отказ CRM.** Найдите его в «Очереди ошибок», сравните поля, поставьте «Снять тестовый отказ» и подтвердите повтор. Успешный шаг склада не перезапускается.
3. **Тестовый заказ → Потерян ответ.** Вместо повтора доступна сверка. Она найдёт уже созданную запись по номеру заказа и отпечатку данных. Убедитесь, что счётчик CRM вырос на **три**, не на четыре.

## Что проверено

| Локальный эксперимент | Наблюдение |
|---|---|
| 1 000 подписанных заказов, 10 потоков | p95 приёма **40,09 и 52,10 мс**; 1 000 успешных запусков и 1 000 записей CRM |
| 100 дополнительных повторов первого события | одна запись для этого заказа |
| 20 заказов без количества | все остановлены до HTTP-отправки |
| Остановка дочернего worker после фиксации в CRM | истёкший lease → сверка → завершение без повторной записи |
| n8n 2.49.9 в отдельном локальном экземпляре | 3 импорта, 3 успешных исполнения, чтение списка через Public API v1 |

Показатели относятся к [первому](docs/load.json) и [повторному прогону](docs/load-repeat.json), не являются SLA. Время p95 на экране считается **до завершения** и включает очередь, в отличие от HTTP p95 до ответа 202. Локальный стенд не даёт общей гарантии exactly-once.

## Стек и навигация

| Задача | Реализация |
|---|---|
| Кабинет и мастер | Next.js 16, React 19, TypeScript; русский интерфейс, словарь RU/EN для навигации |
| Приём событий | FastAPI, HMAC-SHA256, PostgreSQL, атомарные inbox и outbox |
| Исполнение | Celery + Redis как ускоритель, lease и восстановление в PostgreSQL |
| Интеграции | REST-симуляторы, CSV-остатки, read-only запрос к PostgreSQL, опциональный локальный n8n |
| Права | инженер (admin), оператор, наблюдатель; серверный RBAC, Argon2id, CSRF, журнал |
| Документация | [План](PLAN.md) · [Требования](REQUIREMENTS.md) · [Эксплуатация](RUNBOOK.md) · [Безопасность](SECURITY.md) · [Ограничения](LIMITATIONS.md) · [Зависимости](docs/DEPENDENCIES.md) |

[История попыток](docs/screens/02-attempts.png) · [Сверка полей и повтор](docs/screens/03-replay.png) · [Версии сценариев](docs/screens/04-workflows.png) · [Мобильный экран](docs/screens/05-mobile.png)

## English

FlowBridge is a **local integration reliability lab**, not a hosted platform. A fictional store receives signed webhooks and hands off orders to simulated inventory, CRM and notification services. PostgreSQL owns the inbox, immutable workflow versions, leased outbox and recovery history. Redis/Celery accelerates dispatch. Recover transient errors, replay one failed step, or reconcile unknown delivery before attempting another send.

Run `docker compose up --build`, open [the local dashboard](http://127.0.0.1:3181), select a role and click **Открыть демо**. No production accounts or tokens required. The [test report](docs/TEST_REPORT.md) distinguishes measured localhost results from deployment guarantees.
