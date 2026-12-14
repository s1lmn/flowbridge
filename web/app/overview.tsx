"use client";
import { useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Check,
  CircleAlert,
  CircleCheck,
  Cloud,
  Database,
  FileCheck2,
  Inbox,
  MoveRight,
  Timer,
  Warehouse,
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
          <defs>
            <linearGradient id="tint" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#21bba0" stopOpacity=".29" />
              <stop offset="1" stopColor="#21bba0" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0, 1, 2, 3, 4].map((i) => (
            <line
              key={i}
              x1="0"
              y1={14 + i * 50.5}
              x2="1000"
              y2={14 + i * 50.5}
              stroke="#e2e8ed"
              strokeDasharray="5,5"
            />
          ))}
          <polygon
            points={`${point(0, 0).join(",")} ${line("delivered")} ${point(n - 1, 0).join(",")}`}
            fill="url(#tint)"
          />
          <polyline
            points={line("delivered")}
            fill="none"
            stroke="#00967f"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
            strokeWidth="2.6"
          />
          <polyline
            points={line("failed")}
            fill="none"
            stroke="#ec7454"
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
      icon: Activity,
      style: "blue",
      params: range,
      hint: days === 1 ? "За 24 часа" : "За 7 дней",
    },
    {
      title: "Доставлено",
      value: m.delivered,
      icon: CircleCheck,
      style: "green",
      params: { ...range, state: "succeeded" },
      hint: good + " от запусков",
    },
    {
      title: "Сбои",
      value: m.failed,
      icon: CircleAlert,
      style: "red",
      params: { ...range, state: "incidents" },
      hint: "Ошибки и сверка",
    },
    {
      title: "Время p95",
      value: duration(m.p95_ms),
      icon: Timer,
      style: "purple",
      params: { ...range, state: "succeeded" },
      hint: "До завершения",
    },
  ];
  return (
    <>
      <div className="kpis">
        {kpis.map((k) => (
          <button
            key={k.title}
            onClick={() => go("runs", k.params)}
            className="card kpi"
          >
            <span className="split">
              <span>{k.title}</span>
              <span className={"iconBox " + k.style}>
                <k.icon />
              </span>
            </span>
            <strong>{k.value}</strong>
            <small>{k.hint}</small>
          </button>
        ))}
      </div>
      <div className="chartGrid">
        <Volume metrics={m} days={days} />
        <section className="card proof">
          <div className="split">
            <div className="mark">
              <Database /> Northline CRM
            </div>
            <span className="sim">Simulator</span>
          </div>
          <div className="record">
            <strong>{m.receipts}</strong>{" "}
            <span>
              записей
              <br />
              за всё время
            </span>
          </div>
          <div className="route">
            {[
              [Cloud, "Сайт"],
              [Warehouse, "Склад"],
              [FileCheck2, "CRM"],
            ].map(([Icon, title], i) => {
              const Symbol = Icon as typeof Database;
              return (
                <div key={String(title)}>
                  <span className="station">
                    <Symbol />
                    {i === 2 && <Check />}
                  </span>
                  <small>{String(title)}</small>
                  {i < 2 && <MoveRight />}
                </div>
              );
            })}
          </div>
          <button
            className="queue"
            onClick={() => go("runs", { state: "active" })}
          >
            <Inbox />В очереди и работе <b>{m.backlog}</b>
            <ArrowRight />
          </button>
        </section>
      </div>
      <section className="card list">
        <div className="split list-head">
          <h2>
            Последние сбои <span className="count">{m.open_letters}</span>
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
