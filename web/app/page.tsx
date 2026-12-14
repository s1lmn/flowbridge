"use client";
import { useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  ArrowRight,
  Blocks,
  Building2,
  ChevronRight,
  CircleAlert,
  Clock3,
  FileClock,
  LayoutGrid,
  LockKeyhole,
  LogOut,
  Menu,
  PlugZap,
  Plus,
  RefreshCw,
  Send,
  Settings2,
  ShieldCheck,
  Workflow,
  X,
} from "lucide-react";
import {
  Ops,
  Modal,
  Notice,
  type PageId,
  type Session,
  type Params,
  type Metrics,
  type OperationContext,
  keepToken,
  pages,
  request,
  roles,
  useData,
} from "./client";
import { Overview } from "./overview";
import { Connections, Settings, Audit } from "./admin";
import { Executions, Timeline, Simulate } from "./executions";
import { Workflows } from "./workflows";

const icons = {
  overview: LayoutGrid,
  connections: PlugZap,
  workflows: Workflow,
  runs: Activity,
  letters: CircleAlert,
  audit: FileClock,
  settings: Settings2,
};
const subtitles: Record<PageId, string> = {
  overview: "Заказы Northline от приёма до передачи в CRM",
  connections: "Доступ к источникам и локальным получателям",
  workflows: "Версии, маппинг и правила обработки",
  runs: "Каждая попытка связана с исходным событием",
  letters: "Сначала проверьте результат. Затем повторите только неудачный шаг.",
  audit: "Последние 150 действий пользователей и системы",
  settings: "Роль, время и границы стенда",
};
const sections: [string, PageId[]][] = [
  ["Рабочая область", ["overview", "connections", "workflows"]],
  ["Наблюдение", ["runs", "letters", "audit"]],
  ["Система", ["settings"]],
];
function Brand() {
  return (
    <span className="brand">
      <svg
        width="37"
        height="37"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
      >
        <rect width="40" height="40" rx="12" fill="#75edbb" />
        <path
          strokeLinecap="round"
          strokeWidth="5"
          stroke="#133039"
          d="M8 26Q12 8 27 10M13 31q15 0 19-17M10 21h19"
        />
      </svg>
      FlowBridge
    </span>
  );
}

function Login({ start }: { start: (v: Session) => void }) {
  const [role, set] = useState("admin");
  const [password, setPassword] = useState("admin-local");
  const [busy, block] = useState(false);
  const [error, fail] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    block(true);
    fail("");
    try {
      start(await request<Session>("session", { role, password }, "POST"));
    } catch (e) {
      fail(e instanceof Error ? e.message : "Проверьте подключение");
    } finally {
      block(false);
    }
  }
  return (
    <main className="login">
      <div className="loginPitch">
        <Brand />
        <div className="pitch">
          <span className="kicker">NORTHLINE / LOCAL LAB</span>
          <h1>
            Доставка событий
            <br />
            под контролем.
          </h1>
          <p>
            Проследите путь тестового заказа, найдите сбой и восстановите
            доставку без повтора успешных шагов.
          </p>
        </div>
        <div className="loginMap">
          <span>
            <Send />
            Webhook
          </span>
          <i />
          <span>
            <Blocks />
            Склад
          </span>
          <i />
          <span>
            <ShieldCheck />
            CRM
          </span>
        </div>
      </div>
      <div className="loginPanel">
        <form onSubmit={(e) => void submit(e)}>
          <span className="iconBox green">
            <LockKeyhole />
          </span>
          <h2>Вход на стенд</h2>
          <p>Выберите роль. Демо-пароль подставится автоматически.</p>
          <label>
            Роль
            <select
              value={role}
              onChange={(e) => {
                set(e.target.value);
                setPassword(e.target.value + "-local");
              }}
            >
              {["admin", "operator", "viewer"].map((key) => (
                <option key={key} value={key}>
                  {roles[key]}
                </option>
              ))}
            </select>
          </label>
          <label>
            Демо-пароль
            <input
              type="password"
              value={password}
              autoComplete="current-password"
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="primary fill" disabled={busy}>
            {busy ? "Вход…" : "Открыть демо"}
            <ArrowRight />
          </button>
          <small>Только локальные сервисы и синтетические заказы</small>
        </form>
      </div>
    </main>
  );
}

type Ask = { text: string; fn: () => void };
function Workspace({
  session,
  save,
}: {
  session: Session;
  save: (v: Session | null) => void;
}) {
  const [where, navigate] = useState<{
    page: PageId;
    params: Params;
    generation: number;
  }>({ page: "overview", params: {}, generation: 0 });
  const [days, range] = useState(1);
  const [revision, bump] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, tell] = useState("");
  const [problem, fail] = useState("");
  const [ask, question] = useState<Ask | null>(null);
  const [drawer, show] = useState("");
  const [create, open] = useState(false);
  const [menu, toggle] = useState(false);
  const { page, params, generation } = where;
  const stat = useData<Metrics>("metrics?days=" + days, revision, 5000);
  const canWrite = session.role !== "viewer";
  useEffect(() => {
    const hide = window.setTimeout(() => tell(""), 3700);
    return () => window.clearTimeout(hide);
  }, [message]);
  function go(page: PageId, params: Params = {}) {
    navigate((x) => ({ page, params, generation: x.generation + 1 }));
    show("");
    toggle(false);
    window.scrollTo({ top: 0 });
  }
  async function perform(path: string, body?: unknown, method = "POST") {
    if (busy) return null;
    setBusy(true);
    try {
      const result = await request<Record<string, unknown>>(path, body, method);
      bump((n) => n + 1);
      return result;
    } catch (e) {
      fail(e instanceof Error ? e.message : "Не удалось выполнить действие");
      return null;
    } finally {
      setBusy(false);
    }
  }
  async function exit() {
    const result = await perform("session", undefined, "DELETE");
    if (result) save(null);
  }
  const ctx: OperationContext = {
    session,
    canWrite,
    admin: session.role === "admin",
    fact: stat.data,
    show,
    go,
    notify: tell,
    revision,
    update: () => bump((n) => n + 1),
    perform,
    confirm: (text, fn) => question({ text, fn }),
    busy,
  };
  return (
    <Ops.Provider value={ctx}>
      <div className="shell">
        {menu && (
          <button
            className="shade"
            aria-label="Скрыть меню"
            onClick={() => toggle(false)}
          />
        )}
        <aside className={menu ? "visible" : ""}>
          <div className="split">
            <Brand />
            <button
              onClick={() => toggle(false)}
              className="icon mobile"
              aria-label="Закрыть меню"
            >
              <X />
            </button>
          </div>
          <nav aria-label="Навигация">
            {sections.map(([name, links]) => (
              <div key={name}>
                <h4>{name}</h4>
                {links.map((key) => {
                  const Icon = icons[key];
                  return (
                    <button
                      key={key}
                      aria-current={key === page ? "page" : undefined}
                      onClick={() => go(key)}
                    >
                      <Icon />
                      {pages[key]}
                      {key === "letters" && !!stat.data?.open_letters && (
                        <span className="badge">{stat.data.open_letters}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
          <div className="identity">
            <span className="avatar">{roles[session.role][0]}</span>
            <div>
              <b>{roles[session.role]}</b>
              <small>Northline</small>
            </div>
            <button
              className="icon"
              onClick={() => void exit()}
              aria-label="Выйти"
            >
              <LogOut />
            </button>
          </div>
        </aside>
        <main>
          <header>
            <button
              className="icon mobile"
              onClick={() => toggle(true)}
              aria-label="Открыть меню"
            >
              <Menu />
            </button>
            <span className="crumb">
              <Building2 />
              Northline
              <ChevronRight />
              <b>{pages[page]}</b>
            </span>
            <span className="local">
              <i />
              Локальное демо
            </span>
            <button className="zone" onClick={() => go("settings")}>
              <Clock3 />
              {session.timezone}
            </button>
            <button
              className="icon"
              data-busy={busy}
              onClick={() => {
                ctx.update();
                tell("Запрошено обновление");
              }}
              aria-label="Обновить данные"
            >
              <RefreshCw />
            </button>
          </header>
          <div className="content" key={generation}>
            <div className="pageheading">
              <div>
                <h1>{page === "overview" ? "Обзор доставки" : pages[page]}</h1>
                <p>{subtitles[page]}</p>
              </div>
              <div className="actions">
                {page === "overview" && (
                  <div className="switch">
                    {[1, 7].map((n) => (
                      <button
                        key={n}
                        aria-pressed={days === n}
                        onClick={() => range(n)}
                      >
                        {n === 1 ? "24 часа" : "7 дней"}
                      </button>
                    ))}
                  </div>
                )}
                {canWrite &&
                  ["overview", "runs", "letters", "workflows"].includes(
                    page,
                  ) && (
                    <button className="primary" onClick={() => open(true)}>
                      <Plus />
                      Тестовый заказ
                    </button>
                  )}
              </div>
            </div>
            {page === "overview" &&
              (stat.data ? (
                <Overview metrics={stat.data} days={days} />
              ) : (
                <Notice {...stat} />
              ))}
            {page === "connections" && <Connections />}
            {page === "workflows" && <Workflows />}
            {(page === "runs" || page === "letters") && (
              <Executions letters={page === "letters"} params={params} />
            )}
            {page === "audit" && <Audit />}
            {page === "settings" && <Settings save={save} />}
          </div>
        </main>
      </div>
      {drawer && <Timeline id={drawer} close={() => show("")} />}
      {create && <Simulate close={() => open(false)} />}
      {ask && (
        <Modal title="Подтвердите действие" close={() => question(null)}>
          <p>{ask.text}</p>
          <div className="actions modalActions">
            <button className="secondary" onClick={() => question(null)}>
              Назад
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                question(null);
                ask.fn();
              }}
            >
              Подтвердить
            </button>
          </div>
        </Modal>
      )}
      {problem && (
        <Modal title="Действие не выполнено" close={() => fail("")}>
          <p role="alert">{problem}</p>
        </Modal>
      )}
      {message && (
        <div className="toast" role="status">
          {message}
        </div>
      )}
      {busy && (
        <div
          className="progress"
          role="progressbar"
          aria-label="Операция выполняется"
        />
      )}
    </Ops.Provider>
  );
}

export default function Home() {
  const [session, set] = useState<Session | null | undefined>();
  function save(v: Session | null) {
    keepToken(v?.csrf || "");
    set(v);
  }
  useEffect(() => {
    let active = true;
    request<Session | null>("bootstrap")
      .then((v) => {
        if (active) save(v);
      })
      .catch(() => {
        if (active) save(null);
      });
    const expire = () => save(null);
    window.addEventListener("session-expired", expire);
    return () => {
      active = false;
      window.removeEventListener("session-expired", expire);
    };
  }, []);
  if (session === undefined) return <Notice />;
  return session ? (
    <Workspace session={session} save={save} />
  ) : (
    <Login start={save} />
  );
}
