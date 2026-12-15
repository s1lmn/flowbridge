"use client";
import { useState } from "react";
import {
  CircleCheck,
  CircleDashed,
  ChevronLeft,
  ChevronRight,
  Download,
  FilterX,
  RefreshCw,
  RotateCw,
  ScanLine,
  Search,
  Trash2,
} from "lucide-react";
import {
  Diff,
  type Run,
  type Page,
  type Params,
  type Step,
  type Workflows,
  StatusPill,
  Notice,
  Modal,
  JsonView,
  duration,
  format,
  statusName,
  stepName,
  useData,
  useOps,
  qs,
} from "./client";
import { RunTable } from "./overview";

export function Executions({
  letters,
  params,
}: {
  letters: boolean;
  params: Params;
}) {
  const {
    session: { timezone: tz },
    canWrite,
    revision,
  } = useOps();
  const [term, setTerm] = useState(params.q || "");
  const [state, setState] = useState(
    letters ? "incidents" : params.state || "",
  );
  const [window, setWindow] = useState<Params>({
    start: params.start,
    end: params.end,
  });
  const [offset, page] = useState(0);
  const filter = qs({ ...window, state, q: term });
  const { data, error, reload } = useData<Page>(
    "runs?limit=12&offset=" + offset + "&" + filter,
    revision,
    4500,
  );
  const options = letters
    ? ["incidents", "dead", "review"]
    : [
        "",
        "active",
        "queued",
        "working",
        "waiting",
        "succeeded",
        "incidents",
        "dead",
        "review",
        "filtered",
        "cancelled",
      ];
  return (
    <section className="card list">
      <div className="tools">
        <label className="search">
          <Search />
          <input
            aria-label="Поиск события"
            placeholder="Событие, источник или correlation ID"
            value={term}
            onChange={(e) => {
              setTerm(
                e.target.value.replace(/[^a-zA-Z0-9-]/g, "").slice(0, 64),
              );
              page(0);
            }}
          />
        </label>
        <select
          aria-label="Статус"
          value={state}
          onChange={(e) => {
            setState(e.target.value);
            page(0);
          }}
        >
          {options.map((id) => (
            <option value={id} key={id}>
              {id === "active"
                ? "В работе и очереди"
                : id === "incidents"
                  ? "Все сбои"
                  : id === ""
                    ? "Все статусы"
                    : statusName(id)}
            </option>
          ))}
        </select>
        {canWrite && (
          <a className="secondary" href={"/v1/export.csv?" + filter} download>
            <Download />
            CSV
          </a>
        )}
        <button className="icon" aria-label="Обновить список" onClick={reload}>
          <RefreshCw />
        </button>
      </div>
      {window.start && (
        <button
          className="chip"
          onClick={() => {
            setWindow({});
            page(0);
          }}
        >
          <FilterX />
          {format(window.start, tz)} — {format(window.end || null, tz)}
        </button>
      )}
      {data ? (
        <>
          <RunTable items={data.items} compact={letters} />
          <div className="pager">
            <span>
              {offset + Number(Boolean(data.items.length))}–
              {offset + data.items.length} из {data.total}
            </span>
            <button
              aria-label="Предыдущие"
              className="icon"
              disabled={!offset}
              onClick={() => page(offset - 12)}
            >
              <ChevronLeft />
            </button>
            <button
              aria-label="Следующие"
              className="icon"
              disabled={offset + 12 >= data.total}
              onClick={() => page(offset + 12)}
            >
              <ChevronRight />
            </button>
          </div>
        </>
      ) : (
        <Notice error={error} reload={reload} />
      )}
    </section>
  );
}

type Snapshot = {
  run: Run & {
    purged: boolean;
    scenario: string;
    normalized: unknown;
    raw_schema: unknown;
    normalized_schema: unknown;
  };
  steps: {
    position: number;
    definition: Step;
    attempt: number | null;
    state: string | null;
    code: number | null;
    started: string | null;
    duration_ms: number | null;
    snapshot: unknown;
    reason: string | null;
    status: string | null;
    letter_id: number | null;
  }[];
};
type Letter = {
  before: unknown;
  after: unknown;
  step: Step;
  position: number;
  review: boolean;
  can_replay: boolean;
  repairable: boolean;
  attempts: number;
  version: number;
};

function Replay({ id }: { id: number }) {
  const { revision, busy, perform, notify, canWrite, confirm } = useOps();
  const { data, error, reload } = useData<Letter>(
    "dead-letters/" + id,
    revision,
  );
  const [repair, setRepair] = useState(false);
  const [hint, setHint] = useState("");
  if (!data) return <Notice error={error} reload={reload} />;
  async function execute(action: "replay" | "reconcile") {
    const res = await perform(
      "dead-letters/" + id + "/" + action,
      action === "replay" ? { repair } : undefined,
    );
    if (!res) return;
    if (res.result === "manual") {
      setHint(
        "Результат неоднозначен. Повтор заблокирован: нужна ручная проверка реестра.",
      );
      return;
    }
    notify(
      res.result === "missing"
        ? "Запись не найдена. Доступен повтор."
        : res.result === "confirmed"
          ? "Сверка успешна. Без повторной отправки."
          : "Шаг поставлен в очередь",
    );
  }
  return (
    <section className="replay">
      <h3>
        {data.review ? "Сверка заказа и ключа операции" : "Предпросмотр повтора"}
      </h3>
      <p>
        Шаг {data.position + 1} · {stepName(data.step)} · v{data.version}.
        Успешные шаги не запускаются заново.
      </p>
      <Diff before={data.before} after={data.after} />
      {data.repairable && canWrite && data.can_replay && (
        <label className="checkbox">
          <input
            type="checkbox"
            checked={repair}
            onChange={(e) => setRepair(e.target.checked)}
          />
          Снять тестовый отказ в симуляторе
        </label>
      )}
      {!canWrite ? (
        <p>Для действий нужна роль оператора.</p>
      ) : data.review ? (
        <button
          className="primary"
          disabled={busy || !data.before}
          onClick={() => void execute("reconcile")}
        >
          <ScanLine />
          Сверить с получателем
        </button>
      ) : (
        <button
          className="primary"
          disabled={busy || !data.can_replay}
          onClick={() =>
            confirm(
              `Повторить шаг «${stepName(data.step)}» с тем же ключом операции?${repair ? " Тестовый отказ будет снят." : ""}`,
              () => void execute("replay"),
            )
          }
        >
          <RotateCw />
          Повторить шаг
        </button>
      )}
      {!data.before && <p>Данные удалены, повтор невозможен.</p>}
      {hint && <p role="status">{hint}</p>}
    </section>
  );
}

export function Timeline({ id, close }: { id: string; close: () => void }) {
  const {
    session: { timezone: tz },
    revision,
    canWrite,
    perform,
    confirm,
    busy,
    admin,
    notify,
  } = useOps();
  const { data, error, reload } = useData<Snapshot>(
    "runs/" + id + "/steps",
    revision,
    1800,
  );
  const letter = data?.steps.find((s) => s.letter_id)?.letter_id;
  const run = data?.run;
  async function change(action: "cancel" | "payload") {
    const ok = await perform(
      "runs/" + id + "/" + action,
      undefined,
      action === "cancel" ? "POST" : "DELETE",
    );
    if (ok) notify(action === "cancel" ? "Запуск отменён" : "Данные удалены");
  }
  return (
    <Modal title="Карточка запуска" side close={close}>
      {data && run ? (
        <>
          <div className="split runTitle">
            <strong>{run.event_id}</strong>
            <StatusPill value={run.state} />
          </div>
          <div className="meta">
            {run.source} · v{run.version} · {format(run.created_at, tz)}
          </div>
          <div className="correlation">
            <span>Correlation ID</span>
            <code>{id}</code>
          </div>
          <h3>История шагов</h3>
          <div className="timeline">
            {data.steps.map((s, i) => {
              const skipped = s.position < run.position && !s.attempt;
              const status =
                s.state ||
                (skipped
                  ? "skip"
                  : run.state === "cancelled"
                    ? "cancelled"
                    : "pending");
              return (
                <div key={i} className={"attempt " + status}>
                  <span className="marker">
                    {status === "ok" || status === "confirmed" ? (
                      <CircleCheck />
                    ) : (
                      <CircleDashed />
                    )}
                  </span>
                  <div>
                    <div className="split">
                      <b>
                        {s.position + 1}. {stepName(s.definition)}
                      </b>
                      <StatusPill value={status} />
                    </div>
                    <small>
                      {s.attempt
                        ? `${format(s.started, tz, "clock")} · Попытка ${s.attempt}${s.code ? " · HTTP " + s.code : ""} · ${duration(s.duration_ms)}`
                        : "Без отправки"}
                    </small>
                    {s.reason && <p>{s.reason}</p>}
                  </div>
                </div>
              );
            })}
          </div>
          {run.state === "review" && run.reason && (
            <p className="error" role="status">{run.reason}</p>
          )}
          {letter && <Replay key={letter} id={letter} />}
          <details>
            <summary>Схемы и очищенные поля</summary>
            <Diff before={run.raw_schema} after={run.normalized_schema} />
            <JsonView value={run.normalized} />
          </details>
          {canWrite && ["queued", "waiting"].includes(run.state) && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                confirm(
                  "Остановить оставшиеся шаги? Завершённые действия не отменяются.",
                  () => void change("cancel"),
                )
              }
            >
              Отменить ожидание
            </button>
          )}
          {admin &&
            !run.purged &&
            ["succeeded", "cancelled", "filtered", "dead", "review"].includes(
              run.state,
            ) && (
              <button
                className="danger"
                disabled={busy}
                onClick={() =>
                  confirm(
                    "Удалить содержимое события? Сверка и повтор станут невозможны. Идентификаторы и аудит сохранятся.",
                    () => void change("payload"),
                  )
                }
              >
                <Trash2 />
                Удалить данные
              </button>
            )}
        </>
      ) : (
        <Notice error={error} reload={reload} />
      )}
    </Modal>
  );
}

const samples = [
  ["ok", "Обычный заказ", "Склад → CRM → уведомление"],
  ["recover", "Склад недоступен", "Первая попытка вернёт 500, затем успех"],
  ["rate", "Ограничение частоты", "429 и ожидание Retry-After"],
  ["reject", "Отказ CRM", "422 и ручной повтор из очереди ошибок"],
  ["permanent", "Постоянный сбой склада", "503 до исчерпания попыток"],
  ["slow", "Таймаут CRM", "Идемпотентный повтор после принятия"],
  ["disconnect", "Потерян ответ", "Принято без ответа: сначала сверка"],
  ["pending", "CRM ответила 202", "Запрос принят, но запись ещё не подтверждена"],
  ["ambiguous", "Чужая запись в CRM", "Тот же заказ, но другой ключ операции"],
  ["bad", "Неполные данные", "Нет количества: остановка до отправки"],
];
export function Simulate({ close }: { close: () => void }) {
  const { busy, perform, show, revision } = useOps();
  const [scenario, pick] = useState("ok");
  const [source, select] = useState("orders");
  const list = useData<Workflows>("workflows", revision);
  const current = list.data?.items.filter((x) => x.version === x.current);
  const crm = current?.find((v) => v.source === source)?.steps.some(
    (step) => step.target === "crm",
  );
  async function send() {
    const response = await perform("demo", { source, scenario });
    if (response) {
      close();
      show(String(response.correlation_id));
    }
  }
  return (
    <Modal close={close} title="Тестовый заказ">
      <p>Только локальные симуляторы. Настоящих сообщений и платежей нет.</p>
      {current ? (
        <>
          <label>
            Сценарий
            <select value={source} onChange={(e) => {
              select(e.target.value);
              pick("ok");
            }}>
              {current.map((v) => (
                <option key={v.source} value={v.source}>
                  {v.title} · {v.source} · v{v.version}
                </option>
              ))}
            </select>
          </label>
          <div className="radios">
            {samples.filter(([key]) => !["ambiguous", "pending"].includes(key) || crm).map(([key, name, hint]) => (
              <label key={key} className={scenario === key ? "chosen" : ""}>
                <input
                  type="radio"
                  name="sample"
                  checked={scenario === key}
                  onChange={() => pick(key)}
                />
                <span>
                  {name}
                  <small>{hint}</small>
                </span>
              </label>
            ))}
          </div>
          <button
            className="primary fill"
            onClick={() => void send()}
            disabled={busy}
          >
            {busy ? "Приём…" : "Отправить событие"}
          </button>
        </>
      ) : (
        <Notice {...list} />
      )}
    </Modal>
  );
}
