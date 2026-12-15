# FlowBridge · материалы для eloshkarev.ru

**Раздел:** интеграции API / обработка заказов. **Формат:** самостоятельный проект на синтетических данных.

## Карточка RU

**Когда заказ уже в CRM, но сайт не получил ответ.** Вместо повторной отправки оператор сверяет квитанцию. Если совпали номер заказа, данные и ключ операции, цепочка продолжается. Если заказ создала другая интеграция, система не отправляет ложное уведомление.

В локальном испытании 100 повторов одного события не создали вторую запись. Попробуйте сверить один заказ сами, а затем выберите чужую запись.

**Кнопка:** Разобрать спорный заказ.

## Card EN

**What if the CRM saved an order but the website never heard back?** The operator checks both the payload and the operation key. A proven delivery continues without a second write. An identical record created by another feed remains under review.

In a local test, 100 retries of one event still resulted in one CRM record. Compare the two receipts in the browser model.

**Action:** Inspect an order.

## Материалы

- [Виджет RU/EN](../public-demo/index.html) · [обложка](../docs/screens/08-interactive.png) · [мобильный кадр](../docs/screens/09-mobile-demo.png). Для публикации скопировать только файлы `public-demo/` в отдельную папку, открывать как страницу.
- [Панель оператора](../docs/screens/01-overview.png), [неполный ответ 202](../docs/screens/07-pending.png), [чужая запись](../docs/screens/06-conflict.png). Alt: «Сверка квитанции заказа в FlowBridge: уведомление ждёт подтверждения».
- [Запись рабочего стенда, 76 с](../docs/flowbridge.mp4), эпизод 00:47–01:03. Исходная запись показывает потерю ответа, а не дополнительное испытание 202. [Код](https://github.com/s1lmn/flowbridge) · [Протокол измерений](../docs/load-v3.json).

Подключения к корпоративной CRM, SLA и финансовая экономия не заявляются. Не публиковать саму лабораторию или ключи.
