"use client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  CheckCircle2,
  CircleAlert,
  LoaderCircle,
  RefreshCw,
  X,
} from "lucide-react";

export type Session = {
  role: "admin" | "operator" | "viewer";
  timezone: string;
  csrf: string;
};
export type PageId =
  | "overview"
  | "connections"
  | "workflows"
  | "runs"
  | "letters"
  | "audit"
  | "settings";
export type Status =
  | "succeeded"
  | "dead"
  | "review"
  | "queued"
  | "working"
  | "waiting"
  | "filtered"
  | "cancelled";
export type Run = {
  id: string;
  state: Status;
  event_id: string;
  version: number;
  title: string;
  source: string;
  position: number;
  created_at: string;
  duration_ms: number | null;
  reason: string | null;
  kind: string;
  target: string | null;
  attempt: number;
  letter_id: number | null;
  review: boolean;
  next_at: string;
};
export type Page = { items: Run[]; total: number; offset: number };
export type Bucket = {
  bucket: number;
  total: number;
  delivered: number;
  failed: number;
  start: string;
  end: string;
};
export type Metrics = {
  total: number;
  delivered: number;
  failed: number;
  p95_ms: number | null;
  receipts: number;
  backlog: number;
  open_letters: number;
  alert: string | null;
  chart: Bucket[];
  start: string;
  end: string;
};
export type Params = {
  state?: string;
  start?: string;
  end?: string;
  q?: string;
};
export type Step = {
  kind: "map" | "http" | "notify" | "delay" | "filter" | "condition";
  target?: string;
  seconds?: number;
  threshold?: number;
  rules?: Rule[];
};
export type Rule = {
  field: string;
  source?: string;
  type: "integer" | "string";
  constant?: string | number;
  required?: boolean;
  default?: number | string;
};
export type Draft = {
  title: string;
  steps: Step[];
  max_attempts: number;
  every_minutes?: number | null;
  sample: Record<string, unknown>;
  base_version: number;
};
export type Version = Draft & {
  source: string;
  version: number;
  current: number;
  created_at: string;
  next_tick: string | null;
};
export type Workflows = { items: Version[]; template: Draft };
export type OperationContext = {
  session: Session;
  canWrite: boolean;
  admin: boolean;
  fact?: Metrics;
  show: (id: string) => void;
  go: (page: PageId, params?: Params) => void;
  notify: (message: string) => void;
  update: () => void;
  revision: number;
  busy: boolean;
  perform: (
    path: string,
    body?: unknown,
    method?: string,
  ) => Promise<Record<string, unknown> | null>;
  confirm: (text: string, fn: () => void) => void;
};
export const Ops = createContext<OperationContext | null>(null);
export const useOps = () => useContext(Ops)!;

export const roles: Record<string, string> = {
  admin: "Инженер",
  operator: "Оператор",
  viewer: "Наблюдатель",
  worker: "Воркер",
  demo: "Стенд",
};
export const copy = {
  ru: {
    overview: "Обзор",
    connections: "Подключения",
    workflows: "Сценарии",
    runs: "Запуски",
    letters: "Очередь ошибок",
    audit: "Аудит",
    settings: "Настройки",
  },
  en: {
    overview: "Overview",
    connections: "Connections",
    workflows: "Workflows",
    runs: "Executions",
    letters: "Dead letters",
    audit: "Audit",
    settings: "Settings",
  },
};
export const pages = copy.ru;
const states: Record<string, string> = {
  succeeded: "Доставлено",
  dead: "Ошибка",
  review: "Нужна сверка",
  working: "В работе",
  waiting: "Ожидание",
  queued: "В очереди",
  filtered: "Отфильтровано",
  cancelled: "Отменено",
  confirmed: "Сверено",
  retry: "Повтор",
  skip: "Пропуск",
  ok: "Успешно",
  offline: "Недоступно",
  online: "Проверено",
  fallback: "Локальный журнал",
  untested: "Не проверено",
  revoked: "Отключено",
  pending: "Ожидается",
};
const kinds: Record<string, string> = {
  map: "Маппинг",
  filter: "Фильтр",
  delay: "Задержка",
  condition: "Условие",
  warehouse: "Склад",
  crm: "CRM",
  notify: "Уведомление",
  legacy: "Архив",
  http: "HTTP",
};
export const stepName = (step: { kind: string; target?: string | null }) =>
  kinds[step.target || step.kind] || step.kind;
export const statusName = (code: string) => states[code] || code;
export function StatusPill({ value }: { value: string }) {
  return (
    <span className={"pill " + value}>
      <i />
      {statusName(value)}
    </span>
  );
}
export function format(
  date: string | null,
  tz: string,
  mode: "hour" | "day" | "full" | "clock" = "full",
) {
  if (!date) return "—";
  const options: Intl.DateTimeFormatOptions =
    mode === "day"
      ? { month: "short", day: "numeric" }
      : mode === "hour"
        ? { hour: "2-digit", minute: "2-digit" }
        : mode === "clock"
          ? { hour: "2-digit", minute: "2-digit", second: "2-digit" }
          : {
              day: "2-digit",
              month: "short",
              hour: "2-digit",
              minute: "2-digit",
            };
  return new Intl.DateTimeFormat("ru-RU", { ...options, timeZone: tz }).format(
    new Date(date),
  );
}
export function duration(value: number | null) {
  if (value === null) return "—";
  return value < 1000
    ? value + " мс"
    : value < 60000
      ? (value / 1000).toLocaleString("ru", { maximumFractionDigits: 2 }) + " с"
      : Math.round(value / 60000) + " мин";
}
export function qs(filter: Params) {
  const result = new URLSearchParams();
  Object.entries(filter).forEach(([key, val]) => {
    if (val) result.set(key, val);
  });
  return result.toString();
}

let csrf = "";
export const keepToken = (value: string) => {
  csrf = value;
};
export async function request<T>(
  path: string,
  body?: unknown,
  method = "GET",
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch("/v1/" + path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
    headers: {
      "X-FlowBridge": "local",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(method === "GET" ? {} : { "X-CSRF-Token": csrf }),
    },
    signal,
    cache: "no-store",
    credentials: "same-origin",
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) {
    if (response.status === 401 && path !== "session")
      window.dispatchEvent(new Event("session-expired"));
    throw new Error(payload?.detail || "Сервис не ответил. Повторите попытку.");
  }
  return payload;
}

export function useData<T>(path: string, revision = 0, poll = 0) {
  const [state, setState] = useState<{
    path: string;
    data?: T;
    error?: string;
  }>({ path: "" });
  const [retry, again] = useState(0);
  const reload = useCallback(() => again((v) => v + 1), []);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let pending = false;
    async function get() {
      if (pending) return;
      pending = true;
      try {
        const data = await request<T>(
          path,
          undefined,
          "GET",
          controller.signal,
        );
        if (!controller.signal.aborted) setState({ path, data });
      } catch (error) {
        if (!controller.signal.aborted)
          setState({
            path,
            error: error instanceof Error ? error.message : "Нет подключения",
          });
      } finally {
        pending = false;
      }
    }
    void get();
    const timer = poll ? window.setInterval(get, poll) : undefined;
    return () => {
      controller.abort();
      if (timer) window.clearInterval(timer);
    };
  }, [path, revision, poll, retry]);
  return { ...(state.path === path ? state : {}), reload };
}

export function Notice({
  error,
  reload,
}: {
  error?: string;
  reload?: () => void;
}) {
  return error ? (
    <div role="alert" className="notice error">
      <CircleAlert />
      {error}
      {reload && (
        <button className="secondary" onClick={reload}>
          <RefreshCw />
          Повторить
        </button>
      )}
    </div>
  ) : (
    <div className="notice" role="status">
      <LoaderCircle className="spin" />
      Загрузка…
    </div>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <CheckCircle2 size={28} />
      {children}
    </div>
  );
}
export function Modal({
  title,
  close,
  wide = false,
  side = false,
  children,
}: {
  title: string;
  close: () => void;
  wide?: boolean;
  side?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className={side ? "drawer" : wide ? "wide" : ""}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="modalHead">
        <h2>{title}</h2>
        <button className="icon" aria-label="Закрыть" onClick={close}>
          <X />
        </button>
      </div>
      <div className="modalBody">{children}</div>
    </dialog>
  );
}
export function JsonView({ value }: { value: unknown }) {
  return (
    <pre>
      {value ? JSON.stringify(value, null, 2) : "Нет сохранённых данных"}
    </pre>
  );
}
export function Diff({ before, after }: { before: unknown; after: unknown }) {
  return (
    <div className="diff">
      <div>
        <h4>Исходные поля</h4>
        <JsonView value={before} />
      </div>
      <div>
        <h4>После маппинга</h4>
        <JsonView value={after} />
      </div>
    </div>
  );
}
