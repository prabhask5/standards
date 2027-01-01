import "./upright";
import { Component, type ComponentChildren, type ComponentType, render } from "preact";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { call, distrust, forget, hush, listen, owes, type Refused, useReach } from "./api";
import { Connect, type Session, SetUp, SignIn } from "./pages/gate";
import { AddPhone, AppsPage, ToApp } from "./pages/apps";
import { PersonPage, SharePage } from "./pages/people";
import { HomePage, useHome } from "./pages/home";
import { MacPage } from "./pages/mac";
import { MachinesPage, MachineView, RunCommand } from "./pages/machines";
import { MetricsPage } from "./pages/metrics";
import { PullPageView, PullsPage } from "./pages/pulls";
import { RepoPage, ReposPage } from "./pages/repos";
import { RunPage, RunsPage } from "./pages/runs";
import { Authorize } from "./pages/agents";
import { SettingsPage } from "./pages/settings";
import { GivenPage } from "./pages/standard";
import { StandardsPage } from "./pages/standards";
import { TestPage, TestsPage } from "./pages/tests";
import { ICONS } from "./icons";
import { kept, tidyKept } from "./kept";
import { dropLock, lockKnows, useLocked } from "./lock";
import { Locked } from "./pages/locked";
import { BASE, turnedOn } from "./mode";
import { folds, once, sinks } from "./motion";
import { opens } from "./opening";
import { PLACES } from "./places";
import { inSafari, sameBell } from "./push";
import { address, go, inside, Link, usePlace } from "./router";
import "./style.css";
import { Away, Back, offerHome, tell, Toast } from "./ui";
import { app, seen, startWorker, wasRenewed } from "./worker";
import { UnderWay, Waiting } from "./loading";

// On a phone four places are always there, and the others are one tap further.
const CLOSE = ["/", "/pulls", "/runs", "/tests"];

/** A part of an address. One that somebody broke is read as it stands. */
const plain = (part: string) => {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
};

function Page({ at, github }: { at: URL; github: boolean }) {
  const [kind = "", owner = "", name = "", id = ""] = at.pathname.split("/").slice(1).map(plain);
  const repo = `${owner}/${name}`;
  if (kind === "let") return <GivenPage key={owner} code={owner} />;
  if (!github && kind !== "settings")
    return (
      <>
        <header class="head">
          <h1>Connect GitHub</h1>
        </header>
        <Connect />
      </>
    );
  switch (kind) {
    case "":
    case "first": // (the link to choose a passcode with, once there is one)
      return <HomePage />;
    case "pulls":
      return id ? <PullPageView key={at.pathname} repo={repo} number={id} /> : <PullsPage at={at} />;
    case "runs":
      return id ? <RunPage key={at.pathname} repo={repo} id={id} /> : <RunsPage />;
    case "tests":
      return name ? <TestPage key={at.href} repo={repo} test={at.searchParams.get("test") ?? ""} /> : <TestsPage />;
    case "metrics":
      return <MetricsPage />;
    case "repos":
      return name ? <RepoPage key={at.pathname} repo={repo} /> : <ReposPage />;
    case "apps":
      return owner === "add" ? (
        <AddPhone />
      ) : owner === "share" ? (
        <SharePage />
      ) : owner === "people" ? (
        <PersonPage id={name ?? ""} />
      ) : owner ? (
        <ToApp id={owner} pull={name} />
      ) : (
        <AppsPage />
      );
    case "machines":
      return id ? (
        <MachineView key={at.pathname} repo={repo} run={id} />
      ) : owner === "new" ? (
        <RunCommand at={at} />
      ) : owner === "mac" ? (
        <MacPage />
      ) : (
        <MachinesPage />
      );
    case "standards":
      return <StandardsPage />;
    case "settings":
      return <SettingsPage at={at} github={github} />;
  }
  return (
    <Trouble of="lost" name="There is nothing here" title="This address leads to no page">
      <p>A link may be from an older version of the dashboard, or not complete.</p>
      <div class="acts">
        <Link to="/" over class="button main">
          Go to the start
        </Link>
      </div>
    </Trouble>
  );
}

/** A picture, and the way out. */
function Trouble({ of, name, title, children }: { of: "lost" | "broke"; name: string; title: string; children: ComponentChildren }) {
  const [Moment, setMoment] = useState<ComponentType<{ of: "lost" | "broke" }>>();
  useEffect(
    () =>
      void import("./pictures").then(
        (p) => setMoment(() => p.Moment),
        () => undefined, // (its place stays empty)
      ),
    [],
  );
  return (
    <div class="trouble">
      <header class="head">
        <h1>{name}</h1>
      </header>
      <div class="scene-of">{Moment && <Moment of={of} />}</div>
      <div class="plate pad">
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}

/** A page that breaks takes only itself with it. */
class Whole extends Component<{ children: ComponentChildren }, { broke: boolean }> {
  override state = { broke: false };
  static override getDerivedStateFromError = () => ({ broke: true });
  override componentDidCatch(e: unknown) {
    console.warn("a page broke:", e);
    distrust();
  }
  override render() {
    if (!this.state.broke) return this.props.children;
    return (
      <Trouble of="broke" name="The line is blocked" title="This page broke">
        <p>Runs go on. Only this page stopped.</p>
        <div class="acts">
          <button type="button" class="button main" onClick={() => this.setState({ broke: false })}>
            Try again
          </button>
          <button type="button" class="button" onClick={() => void app.renew()}>
            Reload
          </button>
        </div>
      </Trouble>
    );
  }
}

/** The places on a phone: a bar that floats above the page, with what does not fit behind More. */
const placeOf = (at: URL) => `/${at.pathname.split("/")[1] ?? ""}`;

function Bar({ count }: { count: Record<string, number> }) {
  const at = usePlace(true);
  const here = placeOf(at);
  const [open, setOpen] = useState(false);
  const rest = PLACES.filter(([to]) => !CLOSE.includes(to));
  const among = rest.some(([to]) => to === here);
  const sheet = useRef<HTMLDivElement>(null);
  const shade = useRef<HTMLDivElement>(null);
  const shut = async () => {
    await sinks(sheet.current, shade.current);
    setOpen(false);
  };
  useLayoutEffect(() => setOpen(false), [at.pathname]); // (gone before the page moves)
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => e.key === "Escape" && void shut();
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [open]);
  return (
    <>
      {open && <div class="shade" ref={shade} onClick={shut} />}
      <nav class="bar" aria-label="Places">
        {open && (
          <div class="sheet" id="more" ref={sheet}>
            {rest.map(([to, name]) => (
              <Link key={to} to={to} over aria-current={here === to ? "page" : undefined}>
                {ICONS[to]}
                <span>{name}</span>
              </Link>
            ))}
          </div>
        )}
        {PLACES.filter(([to]) => CLOSE.includes(to)).map(([to, name]) => (
          <a
            key={to}
            href={address(to)}
            aria-label={name + (count[to] ? `, ${count[to]}` : "")}
            aria-current={here === to ? "page" : undefined}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
              e.preventDefault();
              setOpen(false);
              if (here === to && location.pathname === address(to)) window.scrollTo({ top: 0, behavior: "smooth" });
              go(to, false, "over");
            }}
          >
            <span class="mark">
              {ICONS[to]}
              {!!count[to] && <span class="count">{count[to]}</span>}
            </span>
            <span>{to === "/pulls" ? "PRs" : name}</span>
          </a>
        ))}
        <button
          type="button"
          aria-expanded={open}
          aria-controls="more"
          class={among ? "on" : ""}
          onClick={() => (open ? void shut() : setOpen(true))}
        >
          <span class="mark">{ICONS["more"]}</span>
          <span>More</span>
        </button>
      </nav>
    </>
  );
}

/** What the tab and the Home Screen call it. */
export const NAME = BASE ? "standards demo" : "standards";

function Frame({ session }: { session: Session }) {
  const at = usePlace();
  const home = useHome();
  const needs = home.data?.needs.length ?? 0;
  const pulls = home.data?.repos.reduce((n, r) => n + r.open_pulls, 0) ?? 0;
  const count: Record<string, number> = { "/": needs, "/pulls": pulls };
  const here = placeOf(at);
  const read = home.data !== undefined;
  useEffect(() => {
    document.title = `${needs ? `(${needs}) ` : ""}${NAME}`;
    if (read) app.badge(needs);
  }, [needs, read]);
  useEffect(() => {
    void sameBell();
    if (inSafari()) offerHome();
  }, []);
  useEffect(() => void seen(at.pathname), [at.pathname]);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || (e.target as Element).closest?.("input, select, textarea, dialog")) return;
      const field = document.querySelector<HTMLInputElement>('main input[type="search"]');
      if (!field) return;
      e.preventDefault();
      field.focus();
      field.select();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  const reach = useReach();
  return (
    <div class={`frame ${reach === "here" ? "" : "far"}`}>
      <nav class="rail" aria-label="Places">
        <p class="mark">
          <span>standards</span>
        </p>
        {PLACES.map(([to, name]) => (
          <Link key={to} to={to} over aria-current={here === to ? "page" : undefined}>
            {ICONS[to]}
            <span class="name">{name}</span>
            {!!count[to] && <span class="count">{count[to]}</span>}
          </Link>
        ))}
      </nav>
      <Bar count={count} />
      <main id="main">
        {inside() && <Back key={at.pathname} />}
        {home.data?.first && !here.startsWith("/settings") ? (
          <UnderWay first={home.data.first} />
        ) : (
          <Whole key={at.pathname}>
            <Page at={at} github={session.github} />
          </Whole>
        )}
      </main>
      <div class="foot">
        <Away />
        <Toast />
      </div>
    </div>
  );
}

function App() {
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState("");
  const [locked, open] = useLocked();
  const where = usePlace();
  const ask = useCallback(() => {
    const asked = (owes.is() ? owes.pay() : Promise.resolve()).then(() => call<Session>("GET", "session"));
    asked.then(
      (s) => {
        setError("");
        setSession(s);
        lockKnows(s.passkey);
        if (s.signed_in) return listen();
        // What is on the device is about the owner's server: nothing of it stays.
        hush();
        forget();
        if (s.passcode) dropLock();
        document.title = NAME;
        app.badge(0);
      },
      async (e: Refused) => {
        if (e.status) return setError(e.message);
        // With no signal it opens as it was. Whoever left here is out, whatever the server knows of it.
        const had = (await kept<Session>("session"))?.answer;
        if (owes.is()) {
          hush();
          forget();
          dropLock();
          document.title = NAME;
          app.badge(0);
          setSession((s) => ({ ...(s ?? had ?? OUT), signed_in: false, choose: false }));
        } else if (had?.signed_in) {
          setSession(had);
          listen();
        } else setError(e.message);
      },
    );
  }, []);
  const out = !!session && !session.signed_in;
  useEffect(() => {
    ask();
    const ended = () => {
      tell({ t: "You are signed out.", s: "Sign in to go on.", ms: 4000, key: "out" });
      ask();
    };
    window.addEventListener("signed-out", ended);
    window.addEventListener("left", ask);
    return () => {
      window.removeEventListener("signed-out", ended);
      window.removeEventListener("left", ask);
    };
  }, [ask]);
  // Nothing goes on by itself on the way in: it asks again when there is signal, and when it is looked at.
  useEffect(() => {
    if (!out && !error) return;
    const again = () => !document.hidden && ask();
    const timer = error ? window.setInterval(again, 5000) : 0;
    window.addEventListener("online", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", again);
      document.removeEventListener("visibilitychange", again);
    };
  }, [out, error, ask]);
  if (locked) return <Locked open={open} />;
  if (!session)
    return error ? (
      <main class="gate">
        <Waiting like="list" error={error} again={ask} />
      </main>
    ) : (
      <main class="gate starts">
        <UnderWay />
      </main>
    );
  if (!session.passcode || session.choose) return <SetUp session={session} done={ask} />;
  return session.signed_in && where.pathname === "/oauth/authorize" ? (
    <>
      <Authorize at={where} />
      <div class="foot above">
        <Toast />
      </div>
    </>
  ) : session.signed_in ? (
    <Frame session={session} />
  ) : (
    <>
      <SignIn session={session} done={ask} />
      <div class="foot above">
        <Toast />
      </div>
    </>
  );
}
/** What is known of the way in where nothing is. */
const OUT: Session = { passcode: true, digits: 0, signed_in: false, choose: false, github: true, passkey: false, wait: 0 };

wasRenewed();
if (turnedOn() && !BASE) location.replace(`/demo${location.pathname === "/" ? "" : location.pathname}${location.search}`);
once();
folds();
opens();
startWorker((to) => go(to, false, "over"));
const root = document.getElementById("app")!;
if (!BASE) {
  render(<App />, root);
  void tidyKept();
} else {
  render(
    <main class="gate starts">
      <UnderWay />
    </main>,
    root,
  );
  void import("./demo").then((d) => d.start(App, root));
}
