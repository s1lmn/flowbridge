"use client";
import { useState } from "react";
import {
  Check,
  Database,
  ExternalLink,
  FileSpreadsheet,
  Globe,
  LockKeyhole,
  PlugZap,
  Power,
  RefreshCw,
  Save,
  TestTubeDiagonal,
  Webhook,
  Workflow,
} from "lucide-react";
import {
  type Session,
  Empty,
  Notice,
  StatusPill,
  format,
  roles,
  useData,
  useOps,
} from "./client";

type Connection = {
  id: string;
  label: string;
  kind: string;
  mode: string;
  status: string;
  last_test: string | null;
  credential?: string;
  enabled: boolean;
};
type Journal = {
  mode: "local" | "n8n";
  reason?: string;
  items: {
    id: string;
    source: string;
    state: string;
    created_at: string;
    url?: string;
  }[];
};
const icons: Record<string, typeof Globe> = {
  webhook: Webhook,
  postgres: Database,
  csv: FileSpreadsheet,
  n8n: Workflow,
};
function JournalPanel() {
  const {
    show,
    revision,
    session: { timezone: tz },
  } = useOps();
  const { data, error, reload } = useData<Journal>("n8n/executions", revision);
  return (
    <section className="card list">
      <div className="split list-head">
        <h2>Выполнения n8n</h2>
        <button className="icon" aria-label="Обновить n8n" onClick={reload}>
          <RefreshCw />
        </button>
      </div>
      {data ? (
        <>
          {data.mode === "local" && (
            <p className="inset">
              {data.reason}. Ниже собственные события FlowBridge, не исполнения
              n8n.
            </p>
          )}
          {data.items.length ? (
            data.items.map((row) => {
              const children = (
                <>
                  <span>{row.source}</span>
                  <code>{row.id.slice(0, 10)}</code>
                  <StatusPill value={row.state} />
                  <small>{format(row.created_at, tz)}</small>
                </>
              );
              return row.url ? (
                <a
                  key={row.id}
                  className="journalRow"
                  target="_blank"
                  rel="noreferrer"
                  href={row.url}
                >
                  {children}
                  <ExternalLink />
                </a>
              ) : (
                <button
                  className="journalRow"
                  key={row.id}
                  onClick={() => show(row.id)}
                >
                  {children}
                </button>
              );
            })
          ) : (
            <Empty>Нет доступных запусков</Empty>
          )}
        </>
      ) : (
        <Notice error={error} reload={reload} />
      )}
    </section>
  );
}

export function Connections() {
  const {
    admin,
    canWrite,
    revision,
    perform,
    busy,
    confirm,
    session: { timezone: tz },
    notify,
  } = useOps();
  const { data, error, reload } = useData<Connection[]>(
    "connections",
    revision,
  );
  async function act(item: Connection, action: string) {
    const result = await perform("connections/" + item.id + "/" + action);
    if (result)
      notify(
        item.label +
          ": " +
          (action === "test"
            ? "проверка завершена"
            : action === "restore"
              ? "подключение восстановлено"
              : "подключение отключено"),
      );
  }
  return (
    <>
      {data ? (
        <div className="connections">
          {data.map((item) => {
            const Icon = icons[item.id] || PlugZap;
            return (
              <section className="card connection" key={item.id}>
                <div className="split">
                  <span className="iconBox green">
                    <Icon />
                  </span>
                  <StatusPill value={item.status} />
                </div>
                <h3>{item.label}</h3>
                <span className="mode">
                  {item.kind} · {item.mode}
                </span>
                <p>
                  <LockKeyhole />
                  {item.credential || "Без ключа в кабинете"}
                </p>
                <small>Проверка: {format(item.last_test, tz)}</small>
                {canWrite && (
                  <div className="split actions">
                    {item.enabled && (
                      <button
                        disabled={busy}
                        className="secondary"
                        onClick={() => void act(item, "test")}
                      >
                        <TestTubeDiagonal />
                        Проверить
                      </button>
                    )}
                    {admin && (
                      <button
                        disabled={busy}
                        aria-label={
                          (item.enabled ? "Отключить " : "Включить ") +
                          item.label
                        }
                        className={item.enabled ? "icon" : "secondary"}
                        onClick={() =>
                          confirm(
                            item.enabled
                              ? "Отключить " +
                                  item.label +
                                  "? Новые операции остановятся на этом шаге."
                              : "Восстановить подключение " + item.label + "?",
                            () =>
                              void act(
                                item,
                                item.enabled ? "revoke" : "restore",
                              ),
                          )
                        }
                      >
                        {item.enabled ? (
                          <Power />
                        ) : (
                          <>
                            <Check />
                            Включить
                          </>
                        )}
                      </button>
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      ) : (
        <Notice error={error} reload={reload} />
      )}
      <JournalPanel />
    </>
  );
}

type AuditEntry = {
  id: number;
  actor: string;
  subject: string;
  action: string;
  created_at: string;
};
const actionText: Record<string, string> = {
  login: "Вход",
  logout: "Выход",
  replay: "Повтор шага",
  published: "Публикация версии",
  purged: "Удаление данных",
  cancelled: "Отмена",
  "alert:3": "Три сбоя подряд",
  csv: "Выгрузка CSV",
  timezone: "Часовой пояс",
  revoke: "Отключение",
  restore: "Восстановление",
  dead: "Ошибка",
  review: "На сверку",
  seeded: "Демоданные",
  "simulator.repaired": "Снят тестовый отказ",
  "reconcile.confirmed": "Доставка подтверждена",
  "reconcile.manual": "Ручная сверка",
};
export function Audit() {
  const {
    revision,
    session: { timezone: tz },
    show,
  } = useOps();
  const { data, error, reload } = useData<AuditEntry[]>(
    "audit",
    revision,
    7000,
  );
  if (!data) return <Notice error={error} reload={reload} />;
  return (
    <section className="card list">
      <div className="split list-head">
        <h2>Журнал действий</h2>
        <button className="icon" onClick={reload} aria-label="Обновить аудит">
          <RefreshCw />
        </button>
      </div>
      {data.length ? (
        data.map((row) => (
          <div className="auditRow" key={row.id}>
            <small>{format(row.created_at, tz)}</small>
            <span>{roles[row.actor] || row.actor}</span>
            <b>{actionText[row.action] || row.action}</b>
            {/^[a-f0-9-]{36}$/.test(row.subject) ? (
              <button className="link" onClick={() => show(row.subject)}>
                <code>{row.subject.slice(0, 13)}…</code>
              </button>
            ) : (
              <code>{row.subject}</code>
            )}
          </div>
        ))
      ) : (
        <Empty>Нет действий</Empty>
      )}
    </section>
  );
}

export function Settings({ save }: { save: (session: Session) => void }) {
  const { session, perform, busy, notify } = useOps();
  const [tz, setTz] = useState(session.timezone);
  async function apply() {
    const result = await perform("settings", { timezone: tz });
    if (result) {
      save({ ...session, timezone: tz });
      notify("Часовой пояс сохранён");
    }
  }
  return (
    <div className="settings">
      <section className="card pad">
        <h2>Профиль · {roles[session.role]}</h2>
        <p>
          Время в базе хранится в UTC. Настройка изменит отображение в профиле
          роли.
        </p>
        <label>
          Часовой пояс
          <select
            aria-label="Часовой пояс"
            value={tz}
            onChange={(e) => setTz(e.target.value)}
          >
            {[
              "Europe/Moscow",
              "UTC",
              "Europe/Berlin",
              "Asia/Shanghai",
              "America/New_York",
            ].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
        <button
          className="primary"
          disabled={busy || tz === session.timezone}
          onClick={() => void apply()}
        >
          <Save />
          Сохранить
        </button>
      </section>
      <section className="card pad">
        <h2>Локальная лаборатория</h2>
        <p>
          Northline · одна рабочая область. Только синтетические заказы.
          Содержимое завершённых событий удаляется через семь дней от приёма.
        </p>
        <p>
          Ключи на сервере. Для входящих событий нужны HMAC-SHA256, уникальный
          event_id и метка времени не старше пяти минут.
        </p>
        <a
          href="/v1/openapi.json"
          className="link"
          target="_blank"
          rel="noreferrer"
        >
          Схема OpenAPI <ExternalLink />
        </a>
      </section>
    </div>
  );
}
