# FlowBridge · восстановление заказов между сайтом и CRM

**[Файлы интерактивного демо](public-demo/).** Папку можно открыть через локальный HTTP-сервер или разместить на статическом сайте. Данные вымышленные, перезагрузка сбрасывает сценарий.

**Покупатель оформил заказ. CRM не ответила. Отправить ещё раз или нет?** FlowBridge показывает, на каком шаге остановилась доставка. Если CRM подтвердила именно эту операцию, менеджер может продолжить цепочку без повторной отправки. Если доказательств недостаточно, он видит причину блокировки.

[Интерактивный пример RU/EN](public-demo/) · [English](#english) · [Видео · 76 с](docs/flowbridge.mp4) · [Пример спорного заказа](docs/screens/06-conflict.png) · [Результаты испытаний](docs/TEST_REPORT.md) · [CI](https://github.com/s1lmn/flowbridge/actions/workflows/ci.yml)

**Попробовать без сервера.** Скачайте папку [public-demo](public-demo/) вместе с JS, CSS и значком, откройте `index.html`. Нажмите «Сверить с CRM» и «Повторить 100 раз». Сравните с режимом «Чужая запись в CRM»: обещать доставку по одному совпадению номера заказа нельзя. Это модель в браузере без сетевых вызовов, не подключённый магазин. [Экран](docs/screens/08-interactive.png) · [Мобильный вид](docs/screens/09-mobile-demo.png).

**Видео локального приложения.** В [видео](docs/flowbridge.mp4) с 00:47 до 01:03 CRM принимает заказ, но ответ теряется. Для сравнения откройте [второй случай](docs/screens/06-conflict.png): номер и данные совпадают, а ключ операции другой. Заказ остаётся на сверке, уведомление не уходит.

[![Консоль Northline: сбои за выбранный период, все открытые инциденты и записи в CRM](docs/screens/01-overview.png)](docs/screens/01-overview.png)

Это портфолио-проект с вымышленным магазином Northline. Сайт передаёт подписанное событие, склад проверяет остаток, CRM сохраняет заказ. Получатели работают как локальные HTTP-симуляторы с собственными транзакциями.

**Где пригодится.** Связать витрину, склад и CRM, разобрать зависшие интеграции n8n или сверить потерянные уведомления. Для переноса на другой API сначала нужно определить устойчивый ID события, сроки хранения ключей и способ проверить результат у получателя. В стенде 100 дополнительных отправок одного события дали [одну запись CRM](docs/load-repeat.json). Разные ID одного заказа автоматически не объединяются.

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
3. **Тестовый заказ → Потерян ответ.** Вместо повтора доступна сверка. Она найдёт уже созданную запись по номеру заказа, отпечатку данных и ключу операции. Убедитесь, что счётчик CRM вырос на **три**, не на четыре.

**А если заказ внесла другая интеграция?** Отдельно выберите «Тестовый заказ → Чужая запись в CRM → Отправить событие → Сверить с получателем». Видны причина отказа и незапущенное уведомление. Кнопки повтора нет. [Почему так](ARCHITECTURE.md) · [Проверка конкурирующих попыток](tests/test_engine.py)

**А если CRM ответила 202?** Откройте «Тестовый заказ → CRM ответила 202». [Пока нет квитанции](docs/screens/07-pending.png), уведомление ждёт. Нажмите «Сверить с получателем». В этом примере CRM уже сохранила заказ, поэтому нужна проверка, а не вторая отправка.

## Что проверено

| Локальный эксперимент | Наблюдение |
|---|---|
| 1 000 подписанных заказов после изменения проверки квитанций | HTTP p95 **54,95 мс**, [1 000 подтверждённых цепочек](docs/load-v3.json), 20 некорректных заказов остановлены до отправки |
| 1 000 подписанных заказов, 10 потоков, предыдущая версия | p95 приёма **40,09 и 52,10 мс**; 1 000 успешных запусков и 1 000 записей CRM |
| 100 дополнительных повторов первого события | одна запись для этого заказа |
| 20 заказов без количества | все остановлены до HTTP-отправки |
| Остановка дочернего worker после фиксации в CRM | истёкший lease → сверка → завершение без повторной записи |
| Четыре одновременные сверки одной квитанции | одно подтверждение, одно уведомление; три запроса увидели закрытый инцидент |
| Запись другой операции с теми же данными | автоматическое продолжение и повтор заблокированы; [карточка](docs/screens/06-conflict.png) |
| n8n 2.49.9 в отдельном локальном экземпляре | 3 импорта, 3 успешных исполнения, чтение списка через Public API v1 |

[Текущий](docs/load-v3.json) и два предыдущих прогона ([1](docs/load.json), [2](docs/load-repeat.json)) выполнены локально. Это не SLA. Время p95 на экране считается **до завершения** и включает очередь, в отличие от HTTP p95 до ответа 202. Локальный стенд не даёт общей гарантии exactly-once.

## Стек и навигация

[Демонстрация по шагам](DEMO.md) · [Архитектура](ARCHITECTURE.md) · [OpenAPI](docs/openapi.json) · [Страница кейса для локального просмотра](portfolio/index.html) · [Материалы для eloshkarev.ru](portfolio/CASE.md)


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

**A store sent an order. Did the CRM actually save it?** [Try the bilingual browser model](public-demo/): open the directory’s `index.html`, select **EN**, check a missing acknowledgement, then repeat the event 100 times. Switch to another system’s receipt to see why a matching order ID is not enough. This is a bounded, resettable in-memory simulation, not a live service.

In the full application, [HTTP 202](docs/screens/07-pending.png) or an incomplete receipt pauses downstream notifications. The local recipient must confirm the operation and payload. The [latest signed load run](docs/load-v3.json) includes 1,000 successful orders, 100 duplicates of the first event and 20 invalid orders stopped before delivery. [76-second walkthrough](docs/flowbridge.mp4) · [Client case copy and assets](portfolio/CASE.md).

FlowBridge is a **local integration reliability lab**, not a hosted platform. A fictional store receives signed webhooks and hands off orders to simulated inventory, CRM and notification services. PostgreSQL owns the inbox, immutable workflow versions, leased outbox and recovery history. Redis/Celery accelerates dispatch. Recover transient errors, replay one failed step, or reconcile unknown delivery before attempting another send.

The [mismatched receipt](docs/screens/06-conflict.png) demonstrates why a matching order alone is not proof of delivery. The demo CRM must also confirm the current operation key and the payload fingerprint. Distinct upstream event IDs are **not** automatically merged.

Run `docker compose up --build`, open [the local dashboard](http://127.0.0.1:3181), select a role and click **Открыть демо**. No production accounts or tokens required. The [test report](docs/TEST_REPORT.md) distinguishes measured localhost results from deployment guarantees.
