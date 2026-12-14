"use client";
import { useState } from "react";
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  CalendarClock,
  Check,
  CopyPlus,
  FlaskConical,
  GitBranch,
  Pencil,
  Plus,
  Save,
  Trash2,
  Webhook,
} from "lucide-react";
import {
  type Draft,
  type Rule,
  type Step,
  type Version,
  type Workflows as Data,
  Diff,
  Modal,
  Notice,
  format,
  stepName,
  useData,
  useOps,
  request,
} from "./client";

const aliases: Record<string, string> = {
  order_id: "number",
  qty: "units",
  sku: "product",
  amount: "total",
};
const available: Step[] = [
  { kind: "filter", threshold: 1 },
  { kind: "http", target: "warehouse" },
  { kind: "delay", seconds: 2 },
  { kind: "condition", threshold: 2 },
  { kind: "notify", target: "notify" },
];
type CheckResult = {
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  steps: { state: string }[];
};
const phrase: Record<string, string> = {
  would_run: "Будет выполнен",
  skip: "Пропуск",
  false: "Условие ложно",
};

function Mapping({
  rules,
  change,
  disabled,
}: {
  rules: Rule[];
  change?: (items: Rule[]) => void;
  disabled: boolean;
}) {
  const patch = (i: number, rule: Rule) =>
    change?.(rules.map((r, j) => (i === j ? rule : r)));
  return (
    <div className="mapping">
      {rules.map((rule, i) => {
        const constant = rule.constant !== undefined;
        const sources = [rule.field, aliases[rule.field], "constant"].filter(
          Boolean,
        );
        return (
          <div className="mappingRow" key={rule.field}>
            <div>
              <code>{rule.field}</code>
              {rule.required && <b title="Обязательно"> *</b>}
              <small>{rule.type}</small>
            </div>
            <select
              disabled={disabled}
              aria-label={"Источник " + rule.field}
              value={constant ? "constant" : rule.source}
              onChange={(e) =>
                patch(
                  i,
                  e.target.value === "constant"
                    ? {
                        ...rule,
                        source: undefined,
                        default: undefined,
                        constant: rule.type === "integer" ? 1 : "",
                      }
                    : { ...rule, source: e.target.value, constant: undefined },
                )
              }
            >
              {sources.map((name) => (
                <option key={name} value={name}>
                  {name === "constant" ? "Константа" : name}
                </option>
              ))}
            </select>
            <input
              disabled={disabled}
              aria-label={"Значение " + rule.field}
              value={String((constant ? rule.constant : rule.default) ?? "")}
              placeholder={constant ? "Значение" : "По умолчанию"}
              maxLength={24}
              onChange={(e) =>
                patch(i, {
                  ...rule,
                  [constant ? "constant" : "default"]:
                    e.target.value || undefined,
                })
              }
            />
            <label className="checkbox">
              <input
                disabled={
                  disabled || ["order_id", "sku", "qty"].includes(rule.field)
                }
                type="checkbox"
                checked={!!rule.required}
                onChange={(e) =>
                  patch(i, { ...rule, required: e.target.checked })
                }
              />
              Обяз.
            </label>
          </div>
        );
      })}
    </div>
  );
}

function Wizard({
  initial,
  source: original = "",
  close,
}: {
  initial: Draft;
  source?: string;
  close: () => void;
}) {
  const { admin, confirm, perform, busy, notify } = useOps();
  const [source, setSource] = useState(original);
  const [draft, setDraft] = useState<Draft>({
    title: initial.title,
    steps: initial.steps,
    max_attempts: initial.max_attempts,
    every_minutes: initial.every_minutes || null,
    sample: initial.sample,
    base_version: initial.base_version,
  });
  const [sample, sampleText] = useState(JSON.stringify(draft.sample, null, 2));
  const [loading, wait] = useState(false);
  const [error, warn] = useState("");
  const [dry, tested] = useState<CheckResult | null>(null);
  const [kind, choose] = useState("filter");
  function patch(change: Partial<Draft>) {
    setDraft({ ...draft, ...change });
    tested(null);
    warn("");
  }
  function change(i: number, value: Step) {
    patch({ steps: draft.steps.map((s, j) => (i === j ? value : s)) });
  }
  function move(i: number, delta: number) {
    const steps = [...draft.steps];
    steps.splice(i + delta, 0, steps.splice(i, 1)[0]);
    patch({ steps });
  }
  async function dryRun() {
    warn("");
    tested(null);
    if (!/^[a-z][a-z0-9-]{1,31}$/.test(source)) {
      warn(
        "Имя источника: 2–32 символа, латиница в нижнем регистре, цифры и дефис.",
      );
      return;
    }
    if (draft.title.trim().length < 3) {
      warn("Введите название сценария");
      return;
    }
    let value;
    try {
      value = JSON.parse(sample);
    } catch {
      warn("Проверьте JSON образца");
      return;
    }
    wait(true);
    try {
      const current = { ...draft, sample: value };
      const result = await request<CheckResult>(
        "workflows/" + source + "/dry-run",
        current,
        "POST",
      );
      setDraft(current);
      tested(result);
    } catch (e) {
      warn(e instanceof Error ? e.message : "Ошибка проверки");
    } finally {
      wait(false);
    }
  }
  async function save() {
    const response = await perform("workflows/" + source + "/publish", draft);
    if (response) {
      notify("Опубликована версия " + response.version);
      close();
    } else
      warn("Публикация отклонена. Проверьте версию и уникальность источника.");
  }
  return (
    <Modal
      close={close}
      title={original ? "Новая версия" : "Создать сценарий"}
      wide
    >
      <p>
        Шаблон «Заказ → CRM». Только тестовые значения. При публикации активные
        запуски останутся на старой версии.
      </p>
      <fieldset disabled={loading || busy}>
        <h3>1. Источник и правила</h3>
        <div className="fields">
          <label>
            Название
            <input
              value={draft.title}
              maxLength={56}
              onChange={(e) => patch({ title: e.target.value })}
            />
          </label>
          <label>
            Источник webhook
            <input
              placeholder="north-orders"
              value={source}
              readOnly={!!original}
              onChange={(e) => {
                setSource(e.target.value);
                tested(null);
              }}
            />
          </label>
          <label>
            Максимум попыток
            <input
              type="number"
              min={1}
              max={8}
              value={draft.max_attempts}
              onChange={(e) => patch({ max_attempts: Number(e.target.value) })}
            />
          </label>
          <label>
            Расписание, мин (пусто = выкл.)
            <input
              type="number"
              min={1}
              max={10080}
              value={draft.every_minutes ?? ""}
              onChange={(e) =>
                patch({
                  every_minutes: e.target.value ? Number(e.target.value) : null,
                })
              }
            />
          </label>
        </div>
        <h3>2. Маппинг и порядок шагов</h3>
        <p>
          * Номер NL-…, артикул SKU-… и количество 1–999 обязательны. Для
          псевдонимов обновите JSON образца.
        </p>
        <Mapping
          rules={draft.steps[0].rules || []}
          disabled={false}
          change={(rules) => change(0, { kind: "map", rules })}
        />
        {draft.steps.slice(1).map((s, index) => {
          const i = index + 1;
          return (
            <div className="editStep" key={i}>
              <span className="number">{i + 1}</span>
              <b>{s.kind === "http" ? "HTTP" : stepName(s)}</b>
              {s.kind === "http" && (
                <select
                  aria-label={"Получатель " + i}
                  value={s.target}
                  onChange={(e) => change(i, { ...s, target: e.target.value })}
                >
                  <option value="warehouse">Склад</option>
                  <option value="crm">CRM</option>
                  <option value="legacy">Архив без ключа</option>
                </select>
              )}
              {s.kind === "delay" && (
                <label>
                  сек.
                  <input
                    aria-label={"Задержка " + i}
                    type="number"
                    min={1}
                    max={3600}
                    value={s.seconds}
                    onChange={(e) =>
                      change(i, { ...s, seconds: Number(e.target.value) })
                    }
                  />
                </label>
              )}
              {(s.kind === "filter" || s.kind === "condition") && (
                <label>
                  qty ≥
                  <input
                    aria-label={"Порог " + i}
                    type="number"
                    min={1}
                    max={999}
                    value={s.threshold}
                    onChange={(e) =>
                      change(i, { ...s, threshold: Number(e.target.value) })
                    }
                  />
                </label>
              )}
              <div className="actions">
                <button
                  aria-label="Поднять"
                  className="icon"
                  disabled={i === 1}
                  onClick={() => move(i, -1)}
                >
                  <ArrowUp />
                </button>
                <button
                  aria-label="Опустить"
                  className="icon"
                  disabled={i === draft.steps.length - 1}
                  onClick={() => move(i, 1)}
                >
                  <ArrowDown />
                </button>
                <button
                  aria-label={"Удалить шаг " + (i + 1)}
                  className="icon"
                  onClick={() =>
                    patch({ steps: draft.steps.filter((_, j) => i !== j) })
                  }
                >
                  <Trash2 />
                </button>
              </div>
            </div>
          );
        })}
        <div className="addRow">
          <select
            aria-label="Тип шага"
            value={kind}
            onChange={(e) => choose(e.target.value)}
          >
            {available.map((s) => (
              <option key={s.kind} value={s.kind}>
                {s.kind === "http" ? "HTTP" : stepName(s)}
              </option>
            ))}
          </select>
          <button
            className="secondary"
            disabled={draft.steps.length >= 12}
            onClick={() =>
              patch({
                steps: [
                  ...draft.steps,
                  available.find((s) => s.kind === kind)!,
                ],
              })
            }
          >
            <Plus />
            Добавить шаг
          </button>
        </div>
        <p>
          Фильтр останавливает цепочку, если порог не достигнут. Условие
          пропускает только следующий HTTP-запрос или уведомление.
        </p>
        <h3>3. Проверка без отправки</h3>
        <label>
          Образец JSON
          <textarea
            maxLength={2048}
            spellCheck={false}
            rows={6}
            value={sample}
            onChange={(e) => {
              sampleText(e.target.value);
              tested(null);
            }}
          />
        </label>
        {dry && (
          <>
            <Diff before={dry.before} after={dry.after} />
            <div className="trace">
              {dry.steps.map((v, i) => (
                <span key={i}>
                  {i + 1}. {phrase[v.state]}
                </span>
              ))}
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="actions modalActions">
          <button className="secondary" onClick={() => void dryRun()}>
            <FlaskConical />
            {loading ? "Проверка…" : "Проверить"}
          </button>
          {admin && (
            <button
              className="primary"
              disabled={!dry || busy}
              onClick={() =>
                confirm(
                  `Опубликовать ${source}, версия ${draft.base_version + 1}?${draft.every_minutes ? " Расписание начнёт создавать тестовые заказы." : ""}`,
                  () => void save(),
                )
              }
            >
              <Save />
              Опубликовать
            </button>
          )}
        </div>
      </fieldset>
    </Modal>
  );
}

function Card({ versions }: { versions: Version[] }) {
  const {
    canWrite,
    session: { timezone: tz },
  } = useOps();
  const [selected, select] = useState<number | null>(null);
  const [edit, open] = useState(false);
  const v = versions.find((x) => x.version === selected) || versions[0];
  return (
    <section className="card flowCard">
      <div className="split wrap">
        <div className="line">
          <span className="iconBox green">
            <GitBranch />
          </span>
          <div>
            <h2>{v.title}</h2>
            <small>
              {v.source} · {format(v.created_at, tz)}
            </small>
          </div>
        </div>
        <div className="actions">
          <select
            aria-label="Версия"
            value={v.version}
            onChange={(e) => select(Number(e.target.value))}
          >
            {versions.map((x) => (
              <option key={x.version} value={x.version}>
                v{x.version} {x.current === x.version ? "· активная" : ""}
              </option>
            ))}
          </select>
          {canWrite && (
            <button className="secondary" onClick={() => open(true)}>
              <Pencil />
              Открыть
            </button>
          )}
        </div>
      </div>
      <div className="flowpath">
        {v.steps.map((step, i) => (
          <span key={i}>
            <b>{i + 1}</b>
            {stepName(step)}
            {step.kind === "delay" && " " + step.seconds + " с"}
            {step.threshold && " ≥ " + step.threshold}
            {i !== v.steps.length - 1 && <ArrowRight />}
          </span>
        ))}
      </div>
      <div className="labels">
        <span>
          <Webhook />
          POST /v1/inbox/{v.source}
        </span>
        <span>
          <CalendarClock />
          {v.every_minutes
            ? `Раз в ${v.every_minutes} мин${v.next_tick ? " · " + format(v.next_tick, tz) : ""}`
            : "Без расписания"}
        </span>
        <span>Лимит попыток: {v.max_attempts}</span>
      </div>
      <details>
        <summary>Схема маппинга</summary>
        <Mapping disabled rules={v.steps[0].rules || []} />
      </details>
      {edit && (
        <Wizard
          source={v.source}
          initial={{ ...v, base_version: v.current }}
          close={() => {
            select(null);
            open(false);
          }}
        />
      )}
    </section>
  );
}

export function Workflows() {
  const { revision, admin } = useOps();
  const { data, error, reload } = useData<Data>("workflows", revision);
  const [open, setOpen] = useState(false);
  if (!data) return <Notice error={error} reload={reload} />;
  return (
    <>
      {admin && (
        <div className="template">
          <span>
            <Check />
            Шаблон «Заказ → CRM»
          </span>
          <button className="primary" onClick={() => setOpen(true)}>
            <CopyPlus />
            Создать сценарий
          </button>
        </div>
      )}
      {data.items
        .filter((v) => v.version === v.current)
        .map((x) => (
          <Card
            key={x.source}
            versions={data.items.filter((row) => row.source === x.source)}
          />
        ))}
      {open && <Wizard initial={data.template} close={() => setOpen(false)} />}
    </>
  );
}
