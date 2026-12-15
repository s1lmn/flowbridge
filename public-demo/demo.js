"use strict";
// This is a deterministic browser model, not an API client. Never read query
// strings, clipboard, cookies or storage. The full delivery engine is in api/.
const labels = {
  desk:["Доставка заказов","Order delivery"], reset:["Сбросить","Reset"],
  demo:["Интерактивная модель · тестовые данные","Interactive model · synthetic data"],
  headline:["Заказ оформлен. Он точно в CRM?","Did the order reach the CRM?"],
  intro:["Выберите сбой и решите, можно ли уведомить менеджера без риска создать дубль.","Choose a failure and see when it’s safe to notify the team without creating a duplicate."],
  incident:["Ситуация","Scenario"], lost:["CRM не ответила","No CRM response"],
  pending:["CRM ответила 202","CRM returned 202"], foreign:["Чужая запись в CRM","Another system’s record"],
  rejected:["CRM отклонила заказ","CRM rejected the order"], store:["Сайт","Store"], stock:["Склад","Stock"],
  checked:["В наличии","Available"], notify:["Оповещение","Message"], hold:["На паузе","On hold"],
  delivered:["Принято","Accepted"], noReply:["Нет ответа","No reply"], done:["Готово","Complete"],
  repeatTitle:["А если сайт повторит запрос?","What if the store retries?"],
  repeat:["Повторить 100 раз","Retry 100 times"], repeated:["100 повторов","100 repeats"],
  repeatHint:["Те же данные и тот же ID события.","Same payload and event ID."],
  repeatResult:["Принято 101 обращение. Запуск остался один.","101 requests received. Still only one run."],
  ledger:["Квитанция CRM","CRM receipt"], order:["Номер заказа","Order ID"], hash:["Данные заказа","Payload"],
  key:["Ключ операции","Operation key"], runs:["Запуски","Runs"], writes:["Записи CRM","CRM rows"],
  notices:["Оповещения","Messages"], unknown:["Не проверено","Unchecked"], none:["Записи нет","Absent"],
  same:["Совпадают","Matched"], yes:["Совпадает","Matched"], no:["Другой","Different"],
  safety:["Только в этой вкладке. Нет подключения к CRM и реальных уведомлений. Выбор ситуации запускает пример заново.","Tab-only model. No CRM connection or external messages. Changing the scenario starts a new example."],
  limit:["Защита от дублей действует в пределах одного источника и ID события. Другой ID не объединяется автоматически.","Duplicate detection requires the same source and event ID. A new ID is not merged automatically."],
  review:["Нужна сверка","Check required"], check:["Сверить с CRM","Check CRM receipt"],
  conflict:["Ручная проверка","Manual review"], confirmed:["Подтверждено","Confirmed"], declined:["Отказ","Rejected"],
  lostTitle:["Ответ потерялся после отправки","The response got lost"],
  lostReason:["Запись уже могла появиться. Сначала сравните номер заказа, данные и ключ операции. Пока они не совпадут, оповещение не уйдёт.","The CRM might have saved the order. Check the order ID, payload and operation key before releasing the notification."],
  pendingTitle:["Запрос принят, запись не подтверждена","Accepted is not the same as saved"],
  pendingReason:["Код 202 говорит о приёме запроса. Для продолжения нужно отдельно проверить, сохранила ли CRM именно эту операцию.","HTTP 202 confirms intake, not storage. Ask the CRM whether it recorded this exact operation."],
  foreignTitle:["Заказ мог попасть в CRM другим путём","Another service may have sent this order"],
  foreignReason:["У магазина два канала передачи заказов. Одного совпадения по номеру недостаточно, чтобы считать этот шаг успешным.","The store has two order feeds. A matching order number alone cannot confirm which operation was saved."],
  rejectedTitle:["CRM вернула ошибку 422","CRM rejected the request with 422"],
  rejectedReason:["Склад уже подтвердил остаток. Снимите тестовый отказ и повторите только запись в CRM, сохранив ключ операции.","Stock is already confirmed. Clear the simulated rejection and replay just the CRM step with the original operation key."],
  repair:["Снять отказ и повторить шаг","Clear rejection and retry CRM"],
  manualTitle:["Данные те же, но ключ другой","Same order, different operation"],
  manualReason:["Единственная запись принадлежит другой операции. Повтор и оповещение заблокированы. Оператору нужно проверить источник записи.","The only row belongs to another operation. Replay and notification are blocked until an operator checks its origin."],
  confirmedTitle:["Заказ подтверждён без повтора","Order confirmed without resending"],
  confirmedReason:["Все три признака совпали. В CRM одна запись, менеджеру предназначено одно оповещение. Повторная отправка в CRM не потребовалась.","All three values match. One CRM row, one simulated message. No second write was needed."],
  repairedTitle:["Повторили только запись в CRM","Only the CRM step was retried"],
  repairedReason:["CRM вернула квитанцию. Склад не проверяли второй раз. Менеджер получил одно оповещение в модели.","The CRM returned a final receipt. Stock was checked only once and a single message was recorded in the model."],
  next:["Следующая ситуация","Next scenario"], mismatch:["Другой ключ","Mismatch"],
};
const byId = id => document.getElementById(id);
let language = 0;
const t = key => labels[key][language];
const options = ["lost","pending","foreign","rejected"];
const event = {id:"evt-701", source:"orders", ref:"NL-701", payload:"SKU-42:2", key:"operation-one"};
let history, receipt, outcome, repeated;
const inboxKey = entry => entry.source + "/" + entry.id;
function receive(entry) {
  const key = inboxKey(entry);
  if (!history.has(key)) history.set(key, entry.payload);
}
function start(value = "lost") {
  byId("scenario").value = value;
  outcome = value;
  repeated = false;
  history = new Map();
  receive(event);
  receipt = value === "rejected" ? null :
    {ref:event.ref, payload:event.payload, key:value === "foreign" ? "operation-two" : event.key};
  render();
}
function render() {
  document.documentElement.lang = language ? "en" : "ru";
  document.querySelectorAll("[data-i]").forEach(node => node.textContent = t(node.dataset.i));
  byId("lang").textContent = language ? "RU" : "EN";
  byId("lang").lang = language ? "ru" : "en";
  const set = (id, value) => byId(id).textContent = value;
  const status = (id, state) => byId(id).dataset.state = state;
  const confirmed = outcome === "confirmed" || outcome === "repaired";
  const manual = outcome === "manual";
  const rejected = outcome === "rejected";
  const final = confirmed || manual;
  const tone = confirmed ? "done" : rejected || manual ? "alert" : "wait";
  status("flag",tone);
  status("customer",tone);
  status("notice",confirmed ? "done" : "idle");
  set("incoming",repeated ? "101 → 1" : t("delivered"));
  set("crm", confirmed ? t("done") : rejected ? "HTTP 422" : manual ? t("mismatch") : outcome === "pending" ? "HTTP 202" : t("noReply"));
  set("message",t(confirmed ? "done" : "hold"));
  set("flag",t(confirmed ? "confirmed" : manual ? "conflict" : rejected ? "declined" : "review"));
  set("question",t(outcome+"Title"));
  set("reason",t(outcome+"Reason"));
  set("primary",t(final ? "next" : rejected ? "repair" : "check"));
  set("repeat",t(repeated ? "repeated" : "repeat"));
  byId("repeat").disabled = repeated;
  set("repeatHelp",t(repeated ? "repeatResult" : "repeatHint"));
  set("runs",history.size);
  set("writes",final ? Number(Boolean(receipt)) : rejected ? 0 : "?");
  set("notices",Number(confirmed));
  set("ref",final ? receipt.ref : rejected ? t("none") : t("unknown"));
  set("fingerprint",final ? t("same") : "—");
  set("operation",confirmed ? t("yes") : manual ? t("no") : "—");
  ["ref","fingerprint","operation"].forEach(id => status(id, manual && id === "operation" ? "alert" : final ? "done" : "idle"));
}
byId("primary").addEventListener("click", () => {
  if (!options.includes(outcome)) {
    const next = (options.indexOf(byId("scenario").value)+1) % options.length;
    return start(options[next]);
  }
  if (!receipt) {
    receipt = {ref:event.ref, payload:event.payload, key:event.key};
    outcome = "repaired";
  } else {
    outcome = receipt.ref === event.ref && receipt.payload === event.payload && receipt.key === event.key
      ? "confirmed" : "manual";
  }
  render();
});
byId("repeat").addEventListener("click", () => {
  if (repeated) return;
  for (let i=0; i<100; i++) receive(event);
  repeated = true;
  render();
});
byId("scenario").addEventListener("change", e => start(e.target.value));
byId("reset").addEventListener("click", () => start());
byId("lang").addEventListener("click", () => {language = 1 - language; render();});
start();
