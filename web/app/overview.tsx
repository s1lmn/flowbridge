"use client";
import { useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  CircleAlert,
  Database,
  Workflow,
} from "lucide-react";
import {
  type Bucket,
  type Metrics,
  type Page,
  type Params,
  type Run,
  StatusPill,
  Empty,
  Notice,
  duration,
  format,
  stepName,
  useData,
  useOps,
} from "./client";

function Volume({ metrics: m, days }: { metrics: Metrics; days: number }) {
  const {
    go,
    session: { timezone: tz },
  } = useOps();
  const [hover, setHover] = useState<Bucket | null>(null);
  const n = m.chart.length,
    max = Math.max(
      4,
      Math.ceil(Math.max(...m.chart.map((v) => v.total)) / 4) * 4,
    );
  const point = (i: number, count: number) => [
    ((i + 0.5) * 1000) / n,
    216 - (count / max) * 202,
  ];
  const line = (field: "delivered" | "failed") =>
    m.chart.map((v, i) => point(i, v[field]).join(",")).join(" ");
  const broad: Params = { start: m.start, end: m.end };
  const mode = days === 1 ? "hour" : "day";
  const tip = hover && m.chart.find((x) => x.start === hover.start);
  return (
    <section className="card volume">
      <div className="split charthead">
        <h2>Динамика доставки</h2>
        <div className="legend">
          <button onClick={() => go("runs", { ...broad, state: "succeeded" })}>
            <i />
            Успешно
          </button>
          <button onClick={() => go("runs", { ...broad, state: "incidents" })}>
            <i />
            Ошибки
          </button>
        </div>
      </div>
      <div className="plot">
        <div className="ticks">
          {[4, 3, 2, 1, 0].map((t) => (
            <span key={t}>{(t * max) / 4}</span>
          ))}
        </div>
        <svg
          viewBox="0 0 1000 230"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          {[0, 1, 2, 3, 4].map((i) => (
            <line
              key={i}
              x1="0"
              y1={14 + i * 50.5}
              x2="1000"
              y2={14 + i * 50.5}
              stroke="#dce5db"
            />
          ))}
          <polyline
            points={line("delivered")}
            fill="none"
            stroke="#068774"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
            strokeWidth="2"
          />
          <polyline
            points={line("failed")}
            fill="none"
            stroke="#be5134"
            strokeWidth="1.8"
            vectorEffect="non-scaling-stroke"
            strokeLinejoin="round"
          />
        </svg>
        {m.chart.map((b, i) => (
          <button
            key={b.bucket}
            className="bucket"
            style={{ width: 100 / n + "%", left: (i * 100) / n + "%" }}
            aria-label={`${format(b.start, tz)}: успешно ${b.delivered}, ошибок ${b.failed}`}
            onClick={() => go("runs", { start: b.start, end: b.end })}
            onFocus={() => setHover(b)}
            onBlur={() => setHover(null)}
            onMouseEnter={() => setHover(b)}
            onMouseLeave={() => setHover(null)}
          >
            <i style={{ top: (point(i, b.delivered)[1] * 100) / 230 + "%" }} />
            {b.failed > 0 && (
              <i
                className="fail-dot"
                style={{ top: (point(i, b.failed)[1] * 100) / 230 + "%" }}
              />
            )}
            <span>{format(b.start, tz, mode)}</span>
          </button>
        ))}
        {tip && (
          <div
            className="tooltip"
            style={{
              left: Math.min(64, Math.max(0, (tip.bucket * 100) / n - 7)) + "%",
            }}
          >
            <strong>{format(tip.start, tz)}</strong>
            <div>Доставлено: {tip.delivered}</div>
            <div>Ошибки: {tip.failed}</div>
          </div>
        )}
      </div>
    </section>
  );
}

export function RunTable({
  items,
  compact = false,
}: {
  items: Run[];
  compact?: boolean;
}) {
  const {
    show,
    session: { timezone: tz },
  } = useOps();
  if (!items.length) return <Empty>Здесь пока нет событий</Empty>;
  return (
    <div className={"runTable " + (compact ? "compact" : "")}>
      <div className="runRow colhead">
        <span>Событие</span>
        <span>Шаг</span>
        <span>{compact ? "Причина" : "Время"}</span>
        <span>Статус</span>
        <span>Принято</span>
        <span />
      </div>
      {items.map((run) => (
        <button key={run.id} onClick={() => show(run.id)} className="runRow">
          <span className="runRef">
            <span className="miniIcon">
              <Workflow />
            </span>
            <span>
              <b>{run.event_id}</b>
              <small>
                {run.title} · v{run.version}
              </small>
            </span>
          </span>
          <span className="step">
            <span className="number">{run.position + 1}</span>
            {stepName(run)}
          </span>
          <span className="why">
            {compact ? run.reason : duration(run.duration_ms)}
          </span>
          <span>
            <StatusPill value={run.state} />
          </span>
          <span className="time">{format(run.created_at, tz)}</span>
          <ArrowUpRight className="arrow" />
        </button>
      ))}
    </div>
  );
}

export function Overview({
  metrics: m,
  days,
}: {
  metrics: Metrics;
  days: number;
}) {
  const {
    go,
    revision,
    session: { timezone: tz },
  } = useOps();
  const latest = useData<Page>("runs?state=incidents&limit=5", revision, 5000);
  const range = { start: m.start, end: m.end };
  const good = m.total
    ? ((100 * m.delivered) / m.total).toLocaleString("ru", {
        maximumFractionDigits: 1,
      }) + "%"
    : "—";
  const kpis = [
    {
      title: "Всего запусков",
      value: m.total,
      params: range,
      hint: days === 1 ? "За 24 часа" : "За 7 дней",
    },
    {
      title: "Доставлено",
      value: m.delivered,
      params: { ...range, state: "succeeded" },
      hint: good + " от запусков",
    },
    {
      title: "Сбои",
      value: m.failed,
      params: { ...range, state: "incidents" },
      hint: days === 1 ? "За 24 часа" : "За 7 дней",
    },
    {
      title: "Время p95",
      value: duration(m.p95_ms),
      params: { ...range, state: "succeeded" },
      hint: "До завершения",
    },
  ];
  return (
    <>
      <div className="kpis card" aria-label="Показатели доставки">
        {kpis.map((k) => (
          <button
            key={k.title}
            onClick={() => go("runs", k.params)}
            className="kpi"
          >
            <span>{k.title}</span>
            <strong>{k.value}</strong>
            <small>{k.hint}</small>
          </button>
        ))}
      </div>
      <section className="card list">
        <div className="split list-head">
          <h2>
            Открытые сбои · всё время <span className="count">{m.open_letters}</span>
          </h2>
          <button className="link" onClick={() => go("letters")}>
            Все сбои <ArrowRight />
          </button>
        </div>
        {latest.data ? (
          <RunTable items={latest.data.items} compact />
        ) : (
          <Notice {...latest} />
        )}
      </section>
      <div className="chartGrid">
        <Volume metrics={m} days={days} />
        <section className="card proof" aria-label="Состояние получателя">
          <div className="split">
            <h2 className="mark"><Database /> Northline CRM</h2>
            <span className="sim">Симулятор</span>
          </div>
          <dl className="receiver">
            <div className="record"><dt>Записей за всё время</dt><dd><strong>{m.receipts}</strong></dd></div>
            <div><dt>Источник данных</dt><dd>mock-crm</dd></div>
          </dl>
          <button
            className="queue"
            onClick={() => go("runs", { state: "active" })}
          >
            В очереди и работе <b>{m.backlog}</b>
            <ArrowRight />
          </button>
        </section>
      </div>
      {m.alert && (
        <button className="banner" onClick={() => go("audit")}>
          <CircleAlert />
          Три сбоя подряд · {format(m.alert, tz)}
          <span>К аудиту →</span>
        </button>
      )}
    </>
  );
}
